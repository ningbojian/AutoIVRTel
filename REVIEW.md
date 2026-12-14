# 验收记录 — 2026-12-12（已按你的回答更新）

> 10 分钟版：先跑第八节命令，再看第二、三、四、五节。问题已全部确认：Q3 独立仓库、Q6 **端侧 sherpa-onnx + 系统 TTS**、Q8 iOS 本阶段延期。2026-12-12 新增**目标泛化**（转人工 / 查话费 / 查流量 / 查套餐 / 查账单）和**有序目标链**（如“查话费 → 转人工”）。

## 一、这次完成了什么

| 模块 | 状态 | 验证方式 |
|---|---|---|
| 决策核心（事件/动作/会话/结果分类） | 完成，支持 `handoff` / `query` 目标 | 单测 |
| 目标泛化（查询结果 `report` + `goal_reached`） | 完成 | 话费/流量/套餐/账单场景 |
| 有序目标链（查话费 → 转人工 / 查话费 → 查流量） | 完成 | 单测 + 目标链评估 |
| 规则策略（目标优先/人工/循环保护/语音菜单） | 完成 | 6 棵示例树 |
| LLM 策略（OpenAI 兼容 + JSON 校验 + 失败回退 + 重复保护） | 完成，已用真实 key 验证 | Fake client 单测；真实运营商/语音/银行场景 |
| 身份核验强制交接 | 完成 | `identity_check` 场景 |
| 等待/排队/真人事件与模拟时长 | 完成 | `carrier` / `hold_long` 场景 |
| 实时进度摘要 | 完成 | CLI + bridge 每次事件返回 |
| 评估器（目标达成率/到达率/步数/时长） | 完成 | `python -m agent.evaluate` |
| 执行端 HTTP bridge + 协议 | 完成 | BridgeSession 单测 + 实际 HTTP 请求 |
| 自由文本菜单/结果解析（无 meta 时） | 完成，启发式 | 单测 + 纯文本链路测试 |
| 示例 IVR 树 6 棵（默认运营商） | 完成 | 全部跑通 |
| 测试 | 109 个，全部离线通过 | `python -m unittest discover -s tests -v` |
| 自然语言任务入口（意图/槽位/高风险确认） | 完成，规则启发式 | `agent/intake.py` + `/intake` + 单测 |
| Android 执行端 | **V0 通话副驾 + 语音助手入口**（独立仓库）：拨号/免提/系统 ASR/提示/通知/手动确认人工/4 个模拟通话场景/语音模拟/语音任务入口（TTS 播报、麦克风输入、编号选项、槽位追问）；自动 DTMF 与端上 ASR 未实现 | 编译通过；模拟场景已对 bridge 验证；待真机验证 |
| iOS | **端侧不可行；云端模式已写方案** | README / docs |

当前评估结果：

```
规则策略（转人工）：到达真人 5/6，平均步数 5.8，平均模拟时长 15.6s
LLM 策略（真实 key，自动回退 glm-4.5-flash/glm-4-flash-250414）：到达真人 5/6，平均步数 6.0，平均模拟时长 15.8s
规则策略（查话费）：目标达成 3/6（到达真人 2/6），平均步数 4.0，平均模拟时长 12.3s
规则策略（查话费 → 转人工）：全部目标达成 3/6（到达真人 5/6），平均步数 7.0，平均模拟时长 20.2s
```

`identity_check` 不是失败：它在要求输入身份证号前安全交接，结果分类为 `verification_handoff`。查询目标在无查询能力的树上会安全转人工，并标记 `goal_reached=false`。

### 目标泛化（2026-12-12）

以前“成功”写死为到达真人；现在目标有两类：

- **handoff**：转人工。到达真人即完成，`outcome=human`、`goal_reached=true`。
- **query**：查话费、流量、套餐、账单等。策略优先选自助查询入口，IVR 给出答案后返回 `report`，`outcome=goal_reached`、`goal_reached=true`，摘要里带 `result`。
- 查询目标如果树里没有查询入口，会兜底转人工，但 `goal_reached=false`，不会假装完成。
- 身份核验仍然立即交接，与目标类型无关。

实测：

```
python -m agent --goal 查话费
[00] ... -> dtmf 1  # query option: 话费流量查询
[01] ... -> dtmf 1  # query option: 话费查询
[02] 您当前话费余额为 58.30 元... -> report
已完成「查话费」：您当前话费余额为 58.30 元，本月已产生话费 21.70 元。（第 3 步，约 14 秒）

python -m agent --tree agent/trees/bank.json --goal 查账单
已完成「查账单」：您本期信用卡账单为 3,280.50 元，最低还款额为 328.05 元。（第 4 步，约 17 秒）

python -m agent --tree agent/trees/voice_carrier.json --goal 查流量
[00] ... -> speak 查流量
[01] 您本月已使用流量 12.6GB... -> report
```

目标类型默认按文本推断（`查/查询/余额/流量/套餐/账单` → query；`人工/客服` → handoff；`办理/取消/修改/投诉` → handoff），也可用 `--goal-kind handoff|query` 或 bridge 的 `goal_kind` 强制指定。

### 目标链（2026-12-12）

一个目标完成后不再直接结束，而是按顺序继续：

```
查话费 → 转人工
  │
  ├─ 查到余额 → report，记录结果，切换到“转人工”
  │     └─ 后续菜单有 0/人工 → 继续导航 → 真人 → handoff
  └─ 查不到/没有查询入口 → 转人工，查询标记 unresolved
```

规则：

- `--goal 查话费 --goal 转人工`、`--goal "查话费 → 转人工"` 或 bridge `{"goals":["查话费","转人工"]}`。
- 每个目标有 `pending / reached / unresolved` 三种状态，最终 `goals` 数组逐项返回。
- 全部完成才 `goal_reached=true`；部分完成是 `partial`，摘要会明确说哪项没拿到，不假装成功。
- 查询后 IVR 直接挂断、没有返回菜单时，后续目标标记 `unresolved`，带回已查到的结果。
- 人工目标只能放最后；身份核验仍立即交接，所有未完成目标标记 `unresolved`。

实测：

```
python -m agent --goal 查话费 --goal 转人工
...
已完成全部目标：「查话费」您当前话费余额为 58.30 元，本月已产生话费 21.70 元；已到达真人客服，请接管。（第 10 步，约 34 秒）
goal status: 查话费=reached, 转人工=reached

python -m agent --tree agent/trees/hold_long.json --goal 查话费 --goal 转人工
「查话费」未获取到结果；已到达真人客服，请接管并向客服说明。（第 8 步，约 21 秒）
goal status: 查话费=unresolved, 转人工=reached
```

## 二、你的回答与落地

| 编号 | 你的选择 | 落地情况 |
|---|---|---|
| Q1 | 智谱免费版 | 默认模型改为 **GLM-4.7-Flash**（免费文本模型，200K 上下文），base_url `https://open.bigmodel.cn/api/paas/v4/`；`.env.example`、`agent/llm.py` 默认值已更新 |
| Q2 | 用我推荐的 | **薄壳**：只复用 FlashPhone 的通话/音频/DTMF/通知，不直接改它的产品逻辑；README/docs 已更新 |
| Q3 | 用独立仓库（已确认） | 见第三节；Android 执行端将放独立仓库（建议名 `AutoIVRTel-Android`），开始搭薄壳时创建 |
| Q4 | 运营商首发，银行也恼火 | 新增 `carrier.json` 并设为默认；`bank.json` 保留为第二场景 |
| Q5 | 名字先定 AutoIVRTel | 保持不变，以后再改 |
| Q6 | ASR/TTS 是什么、有没有免费；已选 Sherpa | 见第四节；V1 用**系统 TTS + 端侧 sherpa-onnx ASR**，云端 ASR 只作可选备选 |
| Q7 | 需要显示摘要 | 已实现：bridge 每次事件返回 `progress.summary`，完成后返回 `summary`；CLI 也会打印 |
| Q8 | iOS 先延期 | 见第五节；Android 端侧免费先做，iOS 云端付费模式延期到 Android V1 之后 |

### Q1 补充：智谱免费版怎么用

智谱当前免费**文本**模型包括：

- **GLM-4.7-Flash**（200K 上下文，首选）
- GLM-4.5-Flash（128K 上下文，备选）
- GLM-4-Flash-250414（128K 上下文，备选）

设置：

```bash
export LLM_API_KEY=你的智谱APIKey
export LLM_BASE_URL=https://open.bigmodel.cn/api/paas/v4
export LLM_MODEL=glm-4.7-flash
python -m agent --policy llm
```

也可以把这三行写到项目根目录 `.env`，项目会自动读取（`.env` 已被 gitignore，不会提交）。

注意：免费模型有速率/并发限制，具体额度以智谱控制台为准；模型名可能随版本调整。**2026-12-11 实测**：`glm-4.7-flash` 返回 429（错误码 1305「该模型当前访问量过大」），客户端自动回退到 `glm-4.5-flash` 并成功完成决策；连续调用时也会继续退到 `glm-4-flash-250414`。推理模型会先输出思考内容，`max_tokens` 太小会把 JSON 截断，默认已提高到 1200（`LLM_MAX_TOKENS` 可覆盖），截断时自动加倍重试。实时预算默认单次请求 2.5s、一次决策总预算 3.0s（`LLM_TIMEOUT` / `LLM_TOTAL_TIMEOUT` 可覆盖），超时会中止并回退规则策略。ASR/TTS 不属于免费文本模型，见第四节。

## 三、Q3：单仓库 vs 独立仓库（已确认：独立仓库）

| | 单仓库（monorepo） | 独立仓库（推荐） |
|---|---|---|
| 开发体验 | 一次 clone、一次 PR 可同时改协议和执行端 | Python 与 Gradle 工具链分开，各自干净 |
| 上游同步 | FlashPhone 是 fork，嵌进子目录会丢上游历史，难同步/提 PR | fork 保持独立，`upstream` 同步和 PR 都简单 |
| CI/构建 | 要同时装 Python + Android SDK，CI 更重 | 各自 CI，互不影响 |
| 发布 | 核心和 App 版本绑在一起 | 核心、App 可独立发版 |
| 以后商业化 | App 想闭源/上架时不好拆 | 核心开源、App 可闭源，拆分容易 |
| 协议变更 | 原子提交，最方便 | 需要按 `bridge-protocol` 版本协调 |

**我的建议：独立仓库。** 决定性理由是 Android 执行端基于 FlashPhone 的 fork，fork 本身要保留上游历史；把它塞进本仓库子目录会让同步和回馈 PR 都变麻烦。协议用 `docs/bridge-protocol.md` 作为契约，加一个 `version` 字段即可。

如果你更想要"一个仓库一把梭"，monorepo 也能做，只是以后拆的时候要花一次迁移成本。

你已确认：**独立仓库**。Android 仓建议命名 `AutoIVRTel-Android`，开始搭薄壳时创建。

## 四、Q6：ASR 和 TTS 是什么、免费吗（已确认：Sherpa 端侧）

- **ASR**（Automatic Speech Recognition，语音识别）：语音 → 文字。用来"听懂"IVR 菜单。
- **TTS**（Text-to-Speech，语音合成）：文字 → 语音。用来在语音菜单里说"转人工"。
- 它们和 LLM 是三类不同的模型，不是同一个东西。

| 方案 | 费用 | 结论 |
|---|---|---|
| Android 系统 TTS | 免费 | **V1 采用**：零集成、离线，用于"转人工"等短句 |
| Android `SpeechRecognizer` | 免费 | 不采用：为麦克风设计，喂通话音频受限，机型差异大 |
| **sherpa-onnx 端侧 ASR** | 免费（Apache-2.0） | **V1 首选（你已选择）**：离线、音频不出手机、无按分钟费用；需带模型并实测 |
| 智谱 GLM-ASR-2512 | 约 0.012 元/分钟 | **可选备选**：中文/方言准确率高，但需联网、上传音频 |
| 智谱 GLM-TTS | 2 元/万字符 | 可选；V1 用系统 TTS 足够 |

**已确认方案：V1 = 系统 TTS + sherpa-onnx 端侧 ASR。** 你的判断"比较小、不用云端掏钱"成立：

- sherpa-onnx 是运行时库（so/AAR，MB 级），模型是独立的 ONNX 文件；小型流式中文模型通常几十 MB，比 Whisper 大模型小，适合手机实时。
- 音频在设备内处理，不产生云端按分钟费用，也不上传通话内容，隐私更好。

V1 需要实测和注意：

- 真实通话是 8kHz 窄带，要重采样、VAD，并处理免提外放 + 麦克风回采的回声（AEC）。
- 低端机的 CPU/电量/发热/延迟；至少测 `arm64-v8a`，模拟器 x86 另算。
- 运营商名称、套餐名等自定义词汇的准确率；不达标时加热词，或临时切云端备选。
- APK 体积：模型内置或首次启动下载（Play Asset Delivery / 动态功能模块）；许可证商用前核对。
- 云端 ASR（GLM-ASR-2512）保留为**可选模式**，用于低端机、方言/噪声或准确率不达标场景；启用时必须明确告知用户并做 PIPL 评估。

### 端侧 ASR 的打包形态（sherpa-onnx / Whisper）

它们不是单独安装的 App，而是"运行时库 + 模型文件"，随我们的 App 一起分发：

```
用户手机
┌──────────────────────────────────┐
│ 我们的 App（APK）                 │
│  ├─ UI / 通话控制 / DTMF         │
│  ├─ sherpa-onnx 运行时（so/AAR） │
│  └─ 中文模型（内置或首次下载）    │
└──────────────────────────────────┘
```

- **sherpa-onnx**：C++/ONNX 运行时，Android AAR/Kotlin API；模型是独立 ONNX 文件，可内置小的流式中文模型（几十 MB）或首次启动下载。代码 Apache-2.0。
- **Whisper**：通过 whisper.cpp 或 sherpa-onnx 的 Whisper 支持；模型更大、更慢，适合离线/批量，不适合低端机实时。
- **包体**：模型越大 APK 越大；应用商店有体积限制，可用 Play Asset Delivery、动态功能模块或首次下载。
- **ABI**：至少 `arm64-v8a`；模拟器 x86 另算。
- **成本**：CPU/电量/发热；8kHz 通话音频要重采样；准确率通常低于云端。
- **许可证**：sherpa-onnx Apache-2.0；Whisper 代码 MIT；模型各自许可证要核对，商用前确认。

**结论**：V1 默认使用 **sherpa-onnx + 小流式中文模型 + 系统 TTS**；云端 ASR 只作可选备选；不默认捆绑 Whisper 大模型。

## 五、Q8：iOS 为什么现在做不了、怎么覆盖

iOS 的限制是系统级的，不是我们没写：

- 第三方 App **不能读取蜂窝通话的音频**；
- 没有通话中发送 **DTMF** 的公共 API；
- 不能像 Android 无障碍服务那样**跨 App 自动点按**拨号盘；
- 后台执行限制严格；
- CallKit 只适用于 App 自己的 VoIP 通话，不能控制普通电话。

所以在 iOS 上做"免费端侧自动导航"不可行。可行的替代是**云端桥接**：

```
iOS App ──WebRTC/SIP──► 云端网关 ──PSTN──► 商家 IVR
     ▲                                  │
     └──────── 真人接起后桥接用户 ◄──────┘
```

- App 发起的是自己拥有的网络电话，音频和 DTMF 完全可控；
- 网关拨打商家，AI 在云端这通电话上导航；
- 真人接起后，把用户桥接进来；
- 商家看到的是服务号码，不是用户号码。

代价：云线路按分钟计费、需要云端基础设施、国内要处理 B24/备案等电信合规；银行/运营商的实名核验可能更早触发交接。**分发影响**：Android 用免费端侧模式，iOS 用付费云端模式，不会没有 iOS 版本，只是成本结构不同。建议 Android V1 跑通后再做云端。

**你已确认：iOS 本阶段延期，先做 Android 端侧。**

## 六、我替你做的决定（更新）

- **D1** 零运行时依赖，LLM 用标准库 `urllib` 调 OpenAI 兼容接口。
- **D2** LLM 只处理菜单事件；等待、核验、真人、挂断走确定性规则。
- **D3** 默认规则策略；`--policy llm` 才启用 LLM。
- **D4** 身份核验立即交接，绝不输入凭证。
- **D5** 结果分类：`goal_reached` / `human` / `partial` / `verification_handoff` / `ended` / `max_steps` / `incomplete`。
- **D6** 模拟时长是估算（播报 0.8+0.12×字数 秒，等待 3s/tick，排队 3s）。
- **D7** 执行端用 HTTP 文本 bridge，不做音频流。
- **D8** bridge 默认只绑 127.0.0.1、无鉴权。
- **D9** 示例菜单全部虚构。
- **D10** Android 只写方案不写代码（环境没有 SDK/真机）。
- **D11** 默认 LLM 供应商改为智谱，默认模型 `glm-4.7-flash`，可用环境变量覆盖；主模型限流时自动回退 `glm-4.5-flash` / `glm-4-flash-250414`。
- **D12** 默认示例树改为运营商 `carrier.json`，银行树保留。
- **D13** 进度摘要用确定性模板，不调用 LLM，保证实时且零成本；以后可加 LLM 润色。
- **D14** bridge 每次事件返回 `progress`，完成时返回 `summary`，执行端直接展示。
- **D15** iOS 方案记录为云端模式，本阶段不实现。
- **D16** 仓库形态：独立仓库；Android 执行端放 `AutoIVRTel-Android`，与决策端分开。
- **D17** V1 语音方案：**系统 TTS + sherpa-onnx 端侧 ASR**；云端 ASR 仅作可选备选，不默认上传音频。
- **D18** LLM 客户端默认 `max_tokens=1200`，主模型 429/不可用时自动切备选并记住成功模型；截断时加倍预算重试；拒绝不在菜单选项里的 `dtmf`，`speak` 误选按键菜单时映射回对应按键或回退规则。
- **D19** 目标模型升级为 `CallGoal`：`handoff`（转人工）和 `query`（查话费/流量/套餐/账单等）；默认按目标文本推断，可用 `--goal-kind` / `goal_kind` 强制覆盖。
- **D20** 新增 `report` 动作表示“已拿到查询结果”；结果分类增加 `goal_reached`，CLI 以 `goal_reached` 作为退出码 0 的标准，不再只看是否到达真人。
- **D21** 查询目标优先自助入口；没有查询信号时按菜单顺序探索；始终找不到结果则兜底转人工并标记 `goal_reached=false`，不假装完成。
- **D22** 支持有序目标链（建议 1–3 项，人工放最后）：查询 `report` 后切换到下一目标；每项记录 `pending/reached/unresolved`；全部完成才 `goal_reached=true`，部分完成返回 `partial` 并如实说明；结果增补了模拟树的“查询后菜单”，用于演示继续导航。
- **D23** LLM 只能选菜单动作（`dtmf` / `speak` / `request_human` / `wait`）；`report` / `handoff` / `end_call` 由确定性规则产生。handoff 目标下如果菜单直接提供人工入口，LLM 选无关选项会被规则纠正。

- **D24** 延迟优化：`text_understanding.is_wait_prompt` 识别等待/转接/排队播报并直接 `wait`；`RuleBasedPolicy.confident_menu_action` 为明确菜单提供零延迟快路径；`LLMPolicy` 增加决策缓存（上限 256 条，bridge 进程内跨会话共享）；LLM 客户端加硬实时预算（单次请求 2.5s / 一次决策总预算 3.0s，`LLM_TIMEOUT` / `LLM_TOTAL_TIMEOUT` 可调），超时或报错中止并回退规则；bridge 响应增加 `elapsed_ms` 和 `decision_source`。
- **D25** 新增通话前意图对话 `agent/intake.py` 与 `POST /intake`：用户自然语言 → 意图/槽位/确认 → 有序 `goals`。明确查询（查话费/查套餐）直接 ready；查流量/查账单追问月份；歧义输入给编号选项；支持链式目标；`取消/办理/变更/投诉`等高风险操作必须补业务对象并明确确认，确认后只生成 `["转人工"]`，不自行执行。Android 主界面接入 `/intake`，提供 TTS 播报、麦克风输入和选项按钮，ready 后自动填入通话目标。该入口是规则启发式，不替代 `POST /calls` 的直接目标传入。

## 七、已知问题/限制

- **I1** Android 执行端未编译、未真机验证；没有 Android SDK/设备。
- **I2** LLM 客户端已用真实 key 跑通运营商/语音/银行场景；`glm-4.7-flash` 当前过载返回 429（错误码 1305），已自动回退 `glm-4.5-flash` / `glm-4-flash-250414`。免费模型仍可能限流或下线，模型名也可能变动。
- **I3** 等待音乐/排队/真人是事件级模拟，不是音频分类。
- **I4** 模拟时长不是实测。
- **I5** 真实 IVR 菜单千变万化，规则策略只是 baseline。
- **I6** 语音菜单的 `speak` 在模拟器里用关键词匹配，真实环境依赖 ASR。
- **I7** bridge 无鉴权、无 TLS、会话在内存，不适合公网多租户。
- **I8** 未处理打断、DTMF 发送时机、静音超时、动作失败重试。
- **I9** 未做并发/限流/持久化。
- **I10** 合规上线前需复核：用户主动发起、本人号码、不批量外呼、不输入凭证、录音告知、PIPL/电信条例。
- **I11** FlashPhone fork 目前未改动；薄壳实现时补 Apache-2.0 NOTICE。
- **I12** GitHub 组织 OAuth 限制仍在；PAT 约 30 天过期（约 2027-01-10）。
- **I13** ego-browser 有新版本，按技能要求需你批准后才升级。
- **I14** ASR/TTS 不是免费文本模型；V1 用 sherpa-onnx 端侧 ASR + 系统 TTS，不产生云端费用，但需要 8kHz 重采样、AEC 和准确率实测；云端 ASR 仅可选，涉及音频上传、隐私和 PIPL。
- **I15** iOS 端侧不可行；云端模式有线路成本和 B24/备案合规成本；本阶段延期。
- **I16** 免费 LLM 模型可能限流或下线，需要监控并保留备选模型。
- **I17** 端侧 ASR 会把 sherpa-onnx 运行时和中文模型打进 APK 或首次下载，包体/内存/电量/低端机延迟需实测；8kHz 通话音频和免提回声会影响准确率，需 V0/V1 真机采集验证。
- **I18** 目标类型自动推断是启发式：`查/余额/流量/套餐/账单` → query，`办理/取消/修改/投诉` → handoff；歧义目标请用 `--goal-kind` 或 bridge 的 `goal_kind` 显式指定。
- **I19** 查询答案现在有两层来源：执行端可显式传 `meta.goal_reached` / `meta.answer`（更可靠）；只发文本时 bridge 用目标关键词 + 金额/流量/时长单位启发式抽取（如「余额为 58.30 元」「剩余 12.5GB」）。复杂句式、方言和 ASR 错字仍可能漏检。
- **I20** 目标链是顺序执行，依赖查询结果后 IVR 仍提供继续菜单/人工入口；如果查询后直接挂断，后续目标会标记 `unresolved`。暂不支持条件目标（如“余额低于 50 才转人工”）、并行目标或链中多个 handoff。
- **I21** Android V0 已能显示 `report` 结果、在通知里给出提示并继续监听下一目标；还没有 TTS 朗读，也不会自动按 `report` 后的菜单。
- **I22** 目标链目前在模拟树里验证（`carrier`/`bank`/`voice_carrier` 增加了查询后菜单）；真实热线是否有“查询后返回主菜单/转人工”的入口、以及 DTMF 是否仍有效，需要真实采集验证。
- **I23** Android V0 尚未做真实电话验证：系统语音识别在通话中是否可用、免提回声、厂商后台限制都因机型而异；真人接通由用户点「已接通人工」后发送 `human` 事件，暂不能自动检测。App 内置 4 个模拟通话（运营商查话费→转人工、查话费→查流量、银行查账单→转人工、身份核验停止），可在真机上不拨号测试界面、通知和 bridge 决策；另有「语音模拟」模式用系统 TTS 播报、麦克风+系统 ASR 识别并回传 bridge，可测真实音频→文字→决策链路和各段耗时；模拟模式不能替代真实通话验证。
- **I24** 延迟只做了决策端离线验证：还没有真机真实通话的端到端延迟数据（可用 Android 语音模拟先测）；LLM 超时回退规则会牺牲少量导航准确率；决策缓存只在同一 bridge 进程内有效，重启即丢失。
- **I25** 意图对话目前是规则启发式，覆盖固定几类查询/转人工/高风险操作和有限的槽位（月份、业务对象），复杂口语、方言、多个不同查询的槽位组合可能识别不到或需要合并处理；高风险确认后只转人工，不会自动完成办理；真实通话仍不会自动 DTMF，Android 语音输入在降噪/回声环境下需真机验证。

## 八、验收命令（约 10 分钟）

```bash
cd C:/Users/Lenovo/Desktop/job/repos/AutoIVRTel

# 1) 109 个离线测试
python -m unittest discover -s tests -v

# 2) 默认运营商场景：到达真人 + 摘要
python -m agent

# 3) 查询目标：查话费 / 查流量 / 查套餐
python -m agent --goal 查话费
python -m agent --goal 查流量
python -m agent --goal 查套餐

# 4) 目标链：先查话费，再转人工
python -m agent --goal 查话费 --goal 转人工
python -m agent --goal "查话费 → 查流量 → 转人工"
python -m agent --tree agent/trees/hold_long.json --goal 查话费 --goal 转人工

# 5) 银行账单查询
python -m agent --tree agent/trees/bank.json --goal 查账单

# 6) 核验场景：应在输入身份证前交接
python -m agent --tree agent/trees/identity_check.json

# 7) 全场景评估：转人工 + 查询目标 + 目标链
python -m agent.evaluate
python -m agent.evaluate --goal 查话费
python -m agent.evaluate --goal 查话费 --goal 转人工

# 8) bridge（另开一个终端）
python -m agent.bridge --port 8765
curl -s http://127.0.0.1:8765/health
curl -s -X POST http://127.0.0.1:8765/calls -H 'Content-Type: application/json' -d '{"goals":["查话费","转人工"]}'
# 用返回的 call_id 推事件，观察 progress.summary
curl -s -X POST http://127.0.0.1:8765/calls/<call_id>/events \
  -H 'Content-Type: application/json' \
  -d '{"type":"prompt","text":"话费查询请按1，转人工请按0","meta":{"options":[{"digit":"1","label":"话费查询"},{"digit":"0","label":"转人工"}]}}'
```

智谱 LLM（需要 key，不要提交 `.env`）：

```bash
export LLM_API_KEY=...
export LLM_BASE_URL=https://open.bigmodel.cn/api/paas/v4
export LLM_MODEL=glm-4.7-flash
# 4.7 过载会自动切 glm-4.5-flash；也可显式设置：
# export LLM_MODEL=glm-4.5-flash
python -m agent --policy llm
python -m agent --goal 查话费 --policy llm
python -m agent --goal 查话费 --goal 转人工 --policy llm
python -m agent.evaluate --policy llm
python -m agent.evaluate --goal 查话费 --policy llm
python -m agent.evaluate --goal 查话费 --goal 转人工 --policy llm
```

## 九、如果只做三件事（我的优先级）

1. **创建独立 Android 仓库（`AutoIVRTel-Android`）并搭薄壳**：拨号 + 免提 + 系统 TTS + 端侧 sherpa-onnx ASR + 无障碍 DTMF + 查询结果通知 + 真人接管通知；先用 V0 Copilot 验证 8kHz 通话音频的识别效果。
2. **真实运营商热线**，用 Copilot 模式（用户拨号、AI 只提示）跑通，再切自动。
3. **采集 20 条真实 IVR 菜单**，建评测集，量化目标达成率、到达率、步数和真实等待时长。

## 十、本次明确没做

Android 执行端代码、真实热线、音频级状态检测、sherpa-onnx 真机集成、真实 ASR 答案抽取、条件目标（余额低于阈值才转人工）、Android `report` 处理、iOS 云端模式（延期）、公网部署、App 备案/上架、商标查询。

## 参考

- 智谱模型概览（免费模型列表）：<https://docs.bigmodel.cn/cn/guide/start/model-overview>
- 智谱 API 定价（GLM-ASR-2512 / GLM-TTS）：<https://docs.bigmodel.cn/cn/guide/start/pricing>
- 智谱 OpenAI 兼容接口：<https://docs.bigmodel.cn/cn/guide/develop/openai/introduction>
