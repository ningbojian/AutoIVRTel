# Android 执行端方案（尚未实现）

状态：只有设计，没有代码；当前环境没有 Android SDK / 真机，未编译、未上真机。
决策端已经通过 HTTP bridge 与执行端解耦，执行端可以独立开发和替换。

## 目标

用户在自己手机上、用自己的 SIM 号码发起呼叫。App 在后台完成：

```
拨号 → 免提/音频采集 → ASR → 事件 → 决策 → DTMF/TTS/等待 → 查询结果或真人 → 通知用户
```

用户只需要在有查询结果或真人接听时看手机，不需要一直听菜单、按键、等排队。

## 与 FlashPhone 的关系

- Fork：https://github.com/ningbojian/FlashPhone
- 上游：https://github.com/DzsGatsby/FlashPhone （Apache-2.0）

优先复用（在其 fork 上改）：

- 通话控制与前台服务；
- 音频采集、双通道录音、本地加密；
- DTMF 发送；
- 通知与手动接管；
- 多设备控制面 / MCP 工具可参考。

本项目新增：

- IVR 事件提取（菜单文本/选项、等待音乐、排队、真人、查询答案）；
- bridge 客户端；
- 接管/结果 UI 与上下文摘要；
- 目标配置（转人工 / 查话费 / 查流量 / 查套餐 / 查账单 / 有序目标链，例如“查话费 → 转人工”）。

复用代码时保留 Apache-2.0 归属，补 NOTICE；上游通用改进以小型 PR 回馈。

## 模块

```
CallService（前台服务）
  ├─ AudioCapture ──► ASR ──► EventBuilder ──► BridgeClient ──► Action
  ├─ ActionExecutor：DTMF / TTS / 等待 / 结果通知 / 挂断
  ├─ Recorder：本地加密录音
  └─ TakeoverController：通知 + 全屏 Intent + 摘要/结果卡片
```

## 用户可见进度（摘要）

bridge 每次事件都返回 `progress.summary`，执行端必须展示出来，避免黑盒：

- 通知栏/悬浮条：显示“正在按键导航（按 0）”“正在排队：您前面还有3位客户”“正在等待接通人工客服”“正在等待查话费结果”。
- 通话页时间线：最近一次 IVR 播报、按了什么键、当前第几步。
- 真人接起：`handoff` + 全屏通知，显示 `summary`（包含对方最后一句）并响铃/振动。
- 查询完成：`report` + 结果通知，显示 `result` 和“已完成「查话费」：……”，可直接展示或朗读。
- 目标链：`report` 且 `done=false` 时只完成当前目标，显示已完成结果并继续监听下一段菜单；`progress.active_goal` 切到下一项，`progress.goals` 标出每项 `reached/unresolved`。只有 `done=true` 才结束通话并展示最终 `summary`。
- 目标链部分失败（`outcome=partial`）：显示已拿到的结果和未完成项，例如“已查到话费，但没接上人工”，不要显示成全部成功。
- 身份核验：显示“遇到身份核验，已停止自动操作，未输入任何信息，请接管”。

进度文本由决策端确定性生成，不额外调用 LLM，延迟低、零成本。

## 事件提取

| 事件 | 方法 | 备注 |
|---|---|---|
| `prompt` | ASR 文本；正则或 LLM 提取“按1/1号键”选项 | 选项不确定时只发文本，让策略语音/兜底 |
| `hold_music` | VAD 无语音 + 音乐能量；或轻量音频分类 | 真实环境需要分类器，当前决策端只接收事件 |
| `queue` | ASR 关键词：“排队/前面还有/请稍候” | 与等待音乐区分 |
| `human` | 说话人变化 + 无菜单特征 + “您好/我是” | 不确定时先通知用户确认，避免误判 |
| `verification` | “请输入 + 身份证/密码/验证码/卡号” | 立即 `meta.verification=true`，策略交接 |
| `goal_reached` | ASR 文本命中答案模式（余额/流量/套餐 + 数字单位），或 LLM 判断 | 置 `meta.goal_reached=true`、`meta.answer=答案文本`；策略返回 `report`。目标链里执行端不要挂断，继续采集下一段菜单 |

## ASR / TTS 选型

ASR 把通话语音转成文字，TTS 把“转人工”等短句说出来；它们和 LLM 是不同模型。

| 方案 | 费用 | 建议 |
|---|---|---|
| Android 系统 `TextToSpeech` | 免费 | **V1 采用**，用于“转人工”等短句；播报时暂停 ASR 防回声 |
| Android `SpeechRecognizer` | 免费 | 不采用：为麦克风设计，喂通话音频受限，机型差异大 |
| **sherpa-onnx 端侧 ASR** | 免费（Apache-2.0） | **V1 首选（已确认）**：离线、音频不出手机、无按分钟费用；带小型流式中文模型，需实测 |
| 智谱 GLM-ASR-2512 | 约 0.012 元/分钟 | **可选备选**：中文/方言、自定义词汇、准确率高；需用户同意音频上云 |
| 智谱 GLM-TTS | 2 元/万字符 | 可选；MVP 用系统 TTS 足够 |

注意真实通话是 8kHz 窄带，且免提外放+麦克风回采会混入双方声音，需要 AEC、VAD 和自定义词汇。若做云端 ASR，必须明确告知用户并做 PIPL 评估。

### 端侧 ASR 的打包形态（sherpa-onnx / Whisper）

它们**不是单独安装的 App**，而是“运行时库 + 模型文件”，随我们的 App 一起分发：

```
用户手机
┌──────────────────────────────────┐
│ 我们的 App（APK）                 │
│  ├─ UI / 通话控制 / DTMF         │
│  ├─ sherpa-onnx 运行时（so/AAR） │
│  └─ 中文模型（内置或首次下载）    │
└──────────────────────────────────┘
```

- **sherpa-onnx**：C++/ONNX 运行时，提供 Android AAR/Kotlin API；模型是独立 ONNX 文件。可以把小的流式中文模型（几十 MB）放 assets，或首次启动下载。代码 Apache-2.0。
- **Whisper**：通过 whisper.cpp 或 sherpa-onnx 的 Whisper 支持；模型是 ggml/ONNX 文件，通常更大、更慢，适合离线/批量，不适合低端机实时。
- **APK 体积**：模型越大包越大，应用商店有体积限制；可用 Play Asset Delivery、动态功能模块或首次下载。
- **ABI**：至少 `arm64-v8a`；模拟器 x86 另算。
- **运行成本**：CPU/电量/发热；8kHz 通话音频要重采样；准确率通常低于云端。
- **许可证**：sherpa-onnx Apache-2.0；Whisper 代码 MIT；模型各自许可证要核对，商用前确认。

**已确认 V1 方案**：**系统 TTS + sherpa-onnx 端侧 ASR**。音频在设备内处理，没有云端按分钟费用，也避免上传通话内容。需要重点验证：8kHz 重采样、VAD/AEC、低端机 CPU/电量/延迟、`arm64-v8a`、运营商/套餐等自定义词汇准确率、APK 体积（内置或首次下载）。云端 ASR（GLM-ASR-2512）只作**可选备选**，用于低端机、方言/噪声或准确率不达标场景；不默认捆绑 Whisper 大模型。

## 动作执行

- **DTMF**：Android 公共 API 没有通话中 DTMF。可选：
  1. AccessibilityService 点按拨号盘（机型/ROM 相关，首选）；
  2. 带内 DTMF 音频（可能被系统抑制，作为兜底）；
  3. 成为默认拨号器（普通 App 不可行，不采用）。
- **TTS**：免提播报；播报期间暂停 ASR，避免回声自激。
- **handoff**：高优先级通知 + 全屏 Intent + 响铃/振动；停止 TTS 和自动按键；展示“现在到哪一步、对方最后说了什么”。
- **report**：展示/朗读查询结果（`result`）；单目标停止自动按键并结束通话，目标链继续下一项目标；通知里保留目标、已获结果和步数。
- **request_human**：优先按 0；没有 0 时语音说“转人工”。

## 权限（Android 12+）

`CALL_PHONE`、`RECORD_AUDIO`、`FOREGROUND_SERVICE`、`FOREGROUND_SERVICE_MICROPHONE`、`POST_NOTIFICATIONS`；无障碍服务（可选但 DTMF 需要）；电池优化白名单引导。

## 兼容性与限制

- 通话音频采集依赖机型/ROM；部分系统只允许扬声器外放 + 麦克风回采。
- iOS 端侧不可行（蜂窝通话音频、DTMF、跨 App 自动化都受限），见下一节云端模式。
- 建议测试矩阵：Pixel、小米、华为、OPPO/vivo、三星，各 1 台。
- 商店审核：无障碍权限、录音、拨号权限需要明确用途说明。

## iOS 与云端模式

iOS 不允许第三方 App 读取蜂窝通话音频、发送通话中 DTMF，也不允许跨 App 自动点按，所以免费端侧模式只能 Android 先做。iOS（以及不想装 App/受机型限制的 Android 用户）走云端桥接：

```
iOS App ──WebRTC/SIP──► 云端网关 ──PSTN──► 商家 IVR
     ▲                                  │
     └──────── 真人接起后桥接用户 ◄──────┘
```

- App 发起自己拥有的网络电话，音频和 DTMF 完全可控；
- 网关拨打商家，AI 在云端这通电话上导航；
- 真人接起后把用户桥接进来；
- 商家看到服务号码，不是用户号码。

代价：云线路按分钟计费、云端基础设施、国内 B24/备案等电信合规；银行/运营商实名核验可能更早触发交接。建议 Android V1 跑通后再做云端。

## 里程碑

- **V0 Copilot**：用户自己拨号，App 听免提、提示按哪个键，用户按；显示 `progress.summary`。验证端侧 sherpa-onnx 对 8kHz 通话音频的识别、菜单提取和答案提取。
- **V1 Auto**：App 拨号、自动 DTMF/语音、排队等待、查询结果通知、真人接起通知接管；支持“查话费 → 转人工”这类目标链；系统 TTS + 端侧 sherpa-onnx ASR。
- **V2 云端**：SIP/CPaaS 云端线路，覆盖 iOS 和不能装 App 的用户；需要 B24/备案等合规。

## 下一步

1. 克隆 fork，确认能编译、能在测试机拨号。
2. 加 `BridgeClient`（OkHttp/HttpURLConnection 均可），跑通 `/calls` 与 `/events`，展示 `progress.summary`。
3. 接系统 TTS + sherpa-onnx 端侧 ASR（8kHz 重采样、VAD/AEC），跑通 ASR → EventBuilder → bridge 的最小闭环。
4. 实现无障碍 DTMF，测 3 个机型。
5. 实现接管/结果通知与摘要卡片。
6. 用 2 条真实运营商热线做 V0 采集（转人工 + 查话费/流量各一条），回流成评测树。
