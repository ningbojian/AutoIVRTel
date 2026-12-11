# 验收记录 — 2026-12-11（已按你的回答更新）

> 10 分钟版：先跑第八节命令，再看第二、三、四、五节。待你确认的只剩 **Q3 仓库形态** 和 **Q6 语音选型**；其余已按你的回答落地。

## 一、这次完成了什么

| 模块 | 状态 | 验证方式 |
|---|---|---|
| 决策核心（事件/动作/会话/结果分类） | 完成 | 单测 |
| 规则策略（人工优先/目标匹配/循环保护/语音菜单） | 完成 | 6 棵示例树 |
| LLM 策略（OpenAI 兼容 + JSON 校验 + 失败回退 + 重复保护） | 完成，默认智谱免费模型 | Fake client 单测；**未用真实 key 调用** |
| 身份核验强制交接 | 完成 | `identity_check` 场景 |
| 等待/排队/真人事件与模拟时长 | 完成 | `carrier` / `hold_long` 场景 |
| 实时进度摘要 | 完成 | CLI + bridge 每次事件返回 |
| 评估器（到达率/步数/时长/关键动作） | 完成 | `python -m agent.evaluate` |
| 执行端 HTTP bridge + 协议 | 完成 | BridgeSession 单测 + 实际 HTTP 请求 |
| 示例 IVR 树 6 棵（默认运营商） | 完成 | 全部跑通 |
| 测试 | 22 个，全部离线通过 | `python -m unittest discover -s tests -v` |
| Android 执行端 | **未实现，只有方案** | `docs/android-executor.md` |
| iOS | **端侧不可行；云端模式已写方案** | README / docs |

当前评估结果（规则策略）：

```
到达真人 5/6，平均步数 5.8，平均模拟时长 15.5s
```

`identity_check` 不是失败：它在要求输入身份证号前安全交接，结果分类为 `verification_handoff`。

实测摘要示例（carrier 场景）：

```
已到达真人客服，请接管。对方说：您好，很高兴为您服务。（第 7 步，约 20 秒）
```

## 二、你的回答与落地

| 编号 | 你的选择 | 落地情况 |
|---|---|---|
| Q1 | 智谱免费版 | 默认模型改为 **GLM-4.7-Flash**（免费文本模型，200K 上下文），base_url `https://open.bigmodel.cn/api/paas/v4/`；`.env.example`、`agent/llm.py` 默认值已更新 |
| Q2 | 用我推荐的 | **薄壳**：只复用 FlashPhone 的通话/音频/DTMF/通知，不直接改它的产品逻辑；README/docs 已更新 |
| Q3 | 问两种仓库形态的区别 | 见第三节；我推荐**独立仓库**，待你确认 |
| Q4 | 运营商首发，银行也恼火 | 新增 `carrier.json` 并设为默认；`bank.json` 保留为第二场景 |
| Q5 | 名字先定 AutoIVRTel | 保持不变，以后再改 |
| Q6 | ASR/TTS 是什么、有没有免费 | 见第四节；建议系统 TTS + 云端 ASR，待你确认 |
| Q7 | 需要显示摘要 | 已实现：bridge 每次事件返回 `progress.summary`，完成后返回 `summary`；CLI 也会打印 |
| Q8 | iOS 为什么做不了、影响分发 | 见第五节；Android 端侧免费，iOS 走云端付费模式 |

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

注意：免费模型有速率/并发限制，具体额度以智谱控制台为准；模型名可能随版本调整，若 `glm-4.7-flash` 不可用就换 `glm-4.5-flash`。ASR/TTS 不属于免费文本模型，见第四节。

## 三、Q3：单仓库 vs 独立仓库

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

## 四、Q6：ASR 和 TTS 是什么、免费吗

- **ASR**（Automatic Speech Recognition，语音识别）：语音 → 文字。用来"听懂"IVR 菜单。
- **TTS**（Text-to-Speech，语音合成）：文字 → 语音。用来在语音菜单里说"转人工"。
- 它们和 LLM 是三类不同的模型，不是同一个东西。

| 方案 | 费用 | 优点 | 缺点 |
|---|---|---|---|
| Android 系统 TTS | 免费 | 零集成、离线可用 | 音色/中文质量看系统引擎 |
| Android `SpeechRecognizer` | 免费 | 系统自带 | 为麦克风设计，喂通话音频受限；机型差异大 |
| 智谱 GLM-ASR-2512 | 约 0.012 元/分钟（16 元/百万 tokens） | 中文/方言、自定义词汇、准确率高 | 需联网、上传音频，需用户同意与 PIPL 评估 |
| 开源本地 ASR（sherpa-onnx / Whisper） | 免费 | 隐私、离线 | 占 CPU/电量、延迟高；8kHz 通话音频准确率下降；集成工作量大 |
| 智谱 GLM-TTS | 2 元/万字符 | 音质好、支持流式 | 不是免费；MVP 不需要 |

**建议**：V1 用 **系统 TTS（免费）+ 云端 ASR（GLM-ASR-2512）**，并明确告知用户"通话音频会发送到云端做识别"；V2 再加本地 ASR 隐私模式。真实通话是 8kHz 窄带，且免提外放+麦克风回采会有回声，需要 AEC 和自定义词汇（运营商名称、套餐名）。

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

## 六、我替你做的决定（更新）

- **D1** 零运行时依赖，LLM 用标准库 `urllib` 调 OpenAI 兼容接口。
- **D2** LLM 只处理菜单事件；等待、核验、真人、挂断走确定性规则。
- **D3** 默认规则策略；`--policy llm` 才启用 LLM。
- **D4** 身份核验立即交接，绝不输入凭证。
- **D5** 结果分类：`human` / `verification_handoff` / `ended` / `max_steps` / `incomplete`。
- **D6** 模拟时长是估算（播报 0.8+0.12×字数 秒，等待 3s/tick，排队 3s）。
- **D7** 执行端用 HTTP 文本 bridge，不做音频流。
- **D8** bridge 默认只绑 127.0.0.1、无鉴权。
- **D9** 示例菜单全部虚构。
- **D10** Android 只写方案不写代码（环境没有 SDK/真机）。
- **D11** 默认 LLM 供应商改为智谱，默认模型 `glm-4.7-flash`，可用环境变量覆盖。
- **D12** 默认示例树改为运营商 `carrier.json`，银行树保留。
- **D13** 进度摘要用确定性模板，不调用 LLM，保证实时且零成本；以后可加 LLM 润色。
- **D14** bridge 每次事件返回 `progress`，完成时返回 `summary`，执行端直接展示。
- **D15** iOS 方案记录为云端模式，本阶段不实现。

## 七、已知问题/限制

- **I1** Android 执行端未编译、未真机验证；没有 Android SDK/设备。
- **I2** LLM 客户端未用真实 key 调用过；免费模型速率限制未知；模型名可能变动。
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
- **I14** ASR/TTS 不是免费文本模型；云端 ASR 涉及音频上传、隐私和 8kHz/AEC 问题。
- **I15** iOS 端侧不可行；云端模式有线路成本和 B24/备案合规成本。
- **I16** 免费 LLM 模型可能限流或下线，需要监控并保留备选模型。

## 八、明天验收命令（约 10 分钟）

```bash
cd C:/Users/Lenovo/Desktop/job/repos/AutoIVRTel

# 1) 22 个离线测试
python -m unittest discover -s tests -v

# 2) 默认运营商场景：到达真人 + 摘要
python -m agent

# 3) 核验场景：应在输入身份证前交接
python -m agent --tree agent/trees/identity_check.json

# 4) 全场景评估
python -m agent.evaluate

# 5) bridge（另开一个终端）
python -m agent.bridge --port 8765
curl -s http://127.0.0.1:8765/health
curl -s -X POST http://127.0.0.1:8765/calls -H 'Content-Type: application/json' -d '{"goal":"转人工"}'
# 用返回的 call_id 推事件，观察 progress.summary
curl -s -X POST http://127.0.0.1:8765/calls/<call_id>/events \
  -H 'Content-Type: application/json' \
  -d '{"type":"prompt","text":"转人工请按0","meta":{"options":[{"digit":"0","label":"转人工"}]}}'
```

智谱 LLM（需要 key，不要提交 `.env`）：

```bash
export LLM_API_KEY=...
export LLM_BASE_URL=https://open.bigmodel.cn/api/paas/v4
export LLM_MODEL=glm-4.7-flash
python -m agent --policy llm
python -m agent.evaluate --policy llm
```

## 九、如果只做三件事（我的优先级）

1. **确认 Q3/Q6**，然后搭 Android 薄壳：拨号 + 免提 + 系统 TTS + 云端 ASR + 无障碍 DTMF + 真人接管通知。
2. **真实运营商热线**，用 Copilot 模式（用户拨号、AI 只提示）跑通，再切自动。
3. **采集 20 条真实 IVR 菜单**，建评测集，量化到达率、步数和真实等待时长。

## 十、本次明确没做

Android 执行端代码、真实 LLM 调用、真实热线、音频级状态检测、iOS 云端模式、公网部署、App 备案/上架、商标查询。

## 参考

- 智谱模型概览（免费模型列表）：<https://docs.bigmodel.cn/cn/guide/start/model-overview>
- 智谱 API 定价（GLM-ASR-2512 / GLM-TTS）：<https://docs.bigmodel.cn/cn/guide/start/pricing>
- 智谱 OpenAI 兼容接口：<https://docs.bigmodel.cn/cn/guide/develop/openai/introduction>
