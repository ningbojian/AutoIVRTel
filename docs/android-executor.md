# Android 执行端方案（尚未实现）

状态：只有设计，没有代码；当前环境没有 Android SDK / 真机，未编译、未上真机。
决策端已经通过 HTTP bridge 与执行端解耦，执行端可以独立开发和替换。

## 目标

用户在自己手机上、用自己的 SIM 号码发起呼叫。App 在后台完成：

```
拨号 → 免提/音频采集 → ASR → 事件 → 决策 → DTMF/TTS/等待 → 真人接起 → 通知用户接管
```

用户只在真人接听时拿起手机，不需要一直听菜单、按键、等排队。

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

- IVR 事件提取（菜单文本/选项、等待音乐、排队、真人）；
- bridge 客户端；
- 接管 UI 与上下文摘要；
- 目标配置（转人工 / 查账单 / 改套餐……）。

复用代码时保留 Apache-2.0 归属，补 NOTICE；上游通用改进以小型 PR 回馈。

## 模块

```
CallService（前台服务）
  ├─ AudioCapture ──► ASR ──► EventBuilder ──► BridgeClient ──► Action
  ├─ ActionExecutor：DTMF / TTS / 等待 / 挂断
  ├─ Recorder：本地加密录音
  └─ TakeoverController：通知 + 全屏 Intent + 摘要
```

## 事件提取

| 事件 | 方法 | 备注 |
|---|---|---|
| `prompt` | ASR 文本；正则或 LLM 提取“按1/1号键”选项 | 选项不确定时只发文本，让策略语音/兜底 |
| `hold_music` | VAD 无语音 + 音乐能量；或轻量音频分类 | 真实环境需要分类器，当前决策端只接收事件 |
| `queue` | ASR 关键词：“排队/前面还有/请稍候” | 与等待音乐区分 |
| `human` | 说话人变化 + 无菜单特征 + “您好/我是” | 不确定时先通知用户确认，避免误判 |
| `verification` | “请输入 + 身份证/密码/验证码/卡号” | 立即 `meta.verification=true`，策略交接 |

## 动作执行

- **DTMF**：Android 公共 API 没有通话中 DTMF。可选：
  1. AccessibilityService 点按拨号盘（机型/ROM 相关，首选）；
  2. 带内 DTMF 音频（可能被系统抑制，作为兜底）；
  3. 成为默认拨号器（普通 App 不可行，不采用）。
- **TTS**：免提播报；播报期间暂停 ASR，避免回声自激。
- **handoff**：高优先级通知 + 全屏 Intent + 响铃/振动；停止 TTS 和自动按键；展示“现在到哪一步、对方最后说了什么”。
- **request_human**：优先按 0；没有 0 时语音说“转人工”。

## 权限（Android 12+）

`CALL_PHONE`、`RECORD_AUDIO`、`FOREGROUND_SERVICE`、`FOREGROUND_SERVICE_MICROPHONE`、`POST_NOTIFICATIONS`；无障碍服务（可选但 DTMF 需要）；电池优化白名单引导。

## 兼容性与限制

- 通话音频采集依赖机型/ROM；部分系统只允许扬声器外放 + 麦克风回采。
- iOS 不可行（通话音频与 DTMF 限制）。
- 建议测试矩阵：Pixel、小米、华为、OPPO/vivo、三星，各 1 台。
- 商店审核：无障碍权限、录音、拨号权限需要明确用途说明。

## 里程碑

- **V0 Copilot**：用户自己拨号，App 听免提、提示按哪个键，用户按。验证 ASR/事件提取。
- **V1 Auto**：App 拨号、自动 DTMF/语音、排队等待、真人接起通知接管。
- **V2 可选云**：SIP/CPaaS 云端线路，服务不能装 App 的用户；需要 B24/备案等合规。

## 下一步

1. 克隆 fork，确认能编译、能在测试机拨号。
2. 加 `BridgeClient`（OkHttp/HttpURLConnection 均可），跑通 `/calls` 与 `/events`。
3. 实现 ASR → EventBuilder → bridge 的最小闭环。
4. 实现无障碍 DTMF，测 3 个机型。
5. 实现接管通知与摘要。
6. 用 2 条真实热线做 V0 采集，回流成评测树。
