# AutoIVRTel

> 替你拨号、听菜单、按键/说话、排队等待；真人客服接起后，把电话交给你。

开源的全自动 IVR 电话代办 Agent。目标不是陪聊，而是完成一条固定链路：**拨号 → 导航/分流 → 排队等待 → 到达人工坐席 → 通知用户接管**。

当前状态：Python 决策端可完整运行（规则 + LLM + 模拟器 + 评估 + 执行端 HTTP bridge + 实时进度摘要）；LLM 策略默认使用智谱免费文本模型 **GLM-4.7-Flash**，已用真实 key 跑通，过载时自动回退 `glm-4.5-flash`。**Android 执行端尚未实现**，方案见 [docs/android-executor.md](docs/android-executor.md)；V1 语音方案已确定为**端侧 sherpa-onnx ASR + 系统 TTS**。验收记录、待定事项和已知限制见 [REVIEW.md](REVIEW.md)。

## 为什么做

- 打客服要在菜单里反复按键、听等待音乐、盯着人工接入，耐心很快耗尽。
- 现有 AI 通话产品多是"对话代理"，替你和对方聊；本项目是"注意力代理"，只负责把电话送到真人面前。
- 运行在用户自己的手机和号码上：商家看到的是用户本人的号码，能真正完成预约/订座，而不只是信息查询。

## 边界

MVP 只做：到达真人 + 通知/交接。

不做：付款、下单、输入密码/验证码/身份证/银行卡号、冒充用户、批量外呼。
用户主动发起；身份核验环节立即交接；录音默认本地加密、双方告知（执行端实现）。

## 架构

```
┌────────────── Android 执行端（待实现）──────────────┐
│ 拨号/免提 · 音频采集 · ASR · TTS · DTMF · 通知/接管 │
└───────────────────────┬─────────────────────────────┘
                        │ HTTP JSON（事件/动作/进度摘要）
┌───────────────────────▼─────────────────────────────┐
│ Python 决策端                                        │
│  事件 → 策略（规则/LLM）→ 动作 → 日志/指标/摘要     │
│  模拟器（离线评测）· 评估器 · bridge                 │
└─────────────────────────────────────────────────────┘
```

- 手机端负责音频与执行；Python 只做决策，便于离线测试和替换模型。
- 事件：`call_connected` / `ringback` / `prompt` / `hold_music` / `queue` / `human` / `user_takeover` / `call_ended`。
- 动作：`wait` / `dtmf` / `speak` / `request_human` / `handoff` / `end_call`。

## 快速开始

要求 Python ≥ 3.10，零运行时依赖。

```bash
python -m agent                          # 首发场景：运营商热线，规则策略
python -m agent --tree agent/trees/bank.json
python -m agent --tree agent/trees/voice_carrier.json
python -m agent --json                   # JSON 决策日志 + 摘要
python -m unittest discover -s tests -v  # 29 个离线测试
```

评估所有场景：

```bash
python -m agent.evaluate
python -m agent.evaluate --out reports/evaluation.md
```

输出示例：

```
| IVR 树 | 结果 | 步数 | 模拟时长(s) | 关键动作 |
|---|---|---|---|---|
| bank | human | 8 | 23.6 | human picked up |
| carrier | human | 7 | 19.9 | human picked up |
| identity_check | verification_handoff | 2 | 6.2 | identity verification required |
...
到达真人 5/6，平均步数 5.8，平均模拟时长 15.5s
```

### LLM 策略（默认使用智谱免费模型，默认关闭）

智谱 GLM-4.7-Flash 是当前免费文本模型（200K 上下文），接口兼容 OpenAI：

```bash
# Git Bash：复制模板并填入 key（.env 已被 gitignore）
cp .env.example .env
# 或直接设置环境变量
export LLM_API_KEY=你的智谱APIKey
export LLM_BASE_URL=https://open.bigmodel.cn/api/paas/v4
export LLM_MODEL=glm-4.7-flash

python -m agent --policy llm
python -m agent.evaluate --policy llm
```

PowerShell 用 `$env:LLM_API_KEY="..."`。也可以把配置写到项目根目录 `.env`（参考 `.env.example`），项目会自动读取，且不会覆盖已有环境变量。

- 已用真实 key 验证：`glm-4.7-flash` 过载时返回 429 / 错误码 1305，客户端会按 `LLM_FALLBACK_MODELS` 自动尝试 `glm-4.5-flash`、`glm-4-flash-250414`，并记住本次成功的模型。
- 免费推理模型会先输出思考内容；`max_tokens` 太小会把 JSON 截断。默认 `LLM_MAX_TOKENS=1200`，截断时还会自动加倍重试一次。
- 请求带 `response_format={"type":"json_object"}`；若某个兼容端点不支持，会自动去掉该参数重试。
- 换其他 OpenAI 兼容服务只需改 `LLM_BASE_URL` / `LLM_MODEL`；可用 `LLM_FALLBACK_MODELS` 配置逗号分隔的备选模型。
- LLM 只处理菜单事件；等待、身份核验、真人、挂断走确定性规则；调用失败自动回退规则策略。
- 免费模型仍可能限流或下线，具体额度以智谱控制台为准。

实测（2026-12-11，`glm-4.7-flash` 过载时自动回退；连续调用也会退到 `glm-4-flash-250414`）：

```
python -m agent --policy llm
[00] prompt: 欢迎致电示例运营商……转人工请按0  -> dtmf 0
...
outcome=human reached_human=True steps=7 elapsed=19.9s

python -m agent.evaluate --policy llm
到达真人 5/6，平均步数 6.0，平均模拟时长 15.8s
```

### ASR 和 TTS 是什么

- **ASR**（语音识别）：把电话里听到的语音转成文字，决策端才能"看懂"菜单。
- **TTS**（语音合成）：把"转人工"这类短句说出来，用于语音导航。

它们和 LLM 是三类不同的模型。按你的选择，V1 采用 **端侧 sherpa-onnx ASR + 系统自带 TTS**：通话音频不离开手机、没有按分钟计的云端费用，可离线运行。代价是 APK 要带运行时和小型中文模型（可内置或首次下载）、占 CPU/电量，且 8kHz 窄带通话音频需要重采样和准确率实测。智谱 GLM-ASR-2512（约 0.012 元/分钟）保留为可选的云端高准确率模式，GLM-TTS（2 元/万字符）不是 V1 必需。详见 [docs/android-executor.md](docs/android-executor.md)。

注意：sherpa-onnx 不是单独安装的 App，而是"运行时库 + 模型文件"，会随我们的 App 打进 APK 或首次启动下载；用户只装我们的 App。具体见执行端文档的"端侧 ASR 的打包形态"。

### 执行端 bridge

```bash
python -m agent.bridge --port 8765

curl -s -X POST http://127.0.0.1:8765/calls \
  -H 'Content-Type: application/json' -d '{"goal":"转人工"}'

curl -s -X POST http://127.0.0.1:8765/calls/<call_id>/events \
  -H 'Content-Type: application/json' \
  -d '{"type":"prompt","text":"转人工请按0","meta":{"options":[{"digit":"0","label":"转人工"}]}}'
```

完整协议见 [docs/bridge-protocol.md](docs/bridge-protocol.md)。

每次推送事件都会返回 `progress`，可以直接显示给用户：

```json
{
  "action": {"type": "dtmf", "value": "0", "reason": "human option: 转人工"},
  "done": false,
  "progress": {
    "step": 1,
    "outcome": "incomplete",
    "summary": "正在按键导航（按 0）（第 1 步）",
    "last_event": {"type": "prompt", "text": "转人工请按 0"},
    "last_action": {"type": "dtmf", "value": "0", "reason": "human option: 转人工"}
  }
}
```

到达真人时会返回 `summary`，例如“已到达真人客服，请接管。对方说：您好，很高兴为您服务。（第 7 步，约 20 秒）”。执行端用它做通知和接管页，不再是黑盒。

## 身份核验与安全

- `meta.verification=true`，或播报含"请输入 / 请提供"和"身份证 / 密码 / 验证码 / 卡号 / CVV / 安全码" → 立即 `handoff`。
- 不保存、不输入任何密码、验证码、身份证号、银行卡号。
- 连续菜单重复 → `request_human`；到达人工 → `handoff` + 通知用户。
- 仅用户主动发起；不做批量外呼；上线前复核 PIPL 与电信条例。

## 目录

```
agent/
  types.py       事件/动作/目标
  policy.py      规则策略 + LLM 策略（含回退）
  llm.py         OpenAI 兼容客户端与 JSON 动作解析
  simulator.py   JSON IVR 树模拟器（菜单/核验/等待/排队/真人）
  session.py     事件 → 策略 → 动作，日志/结果分类/进度摘要
  bridge.py      执行端 HTTP bridge
  evaluate.py    全场景评估
  trees/         6 棵示例 IVR 树（虚构菜单，默认运营商）
tests/           29 个离线测试
docs/            执行端方案与 bridge 协议
REVIEW.md        验收记录：决定、疑问、限制
```

## 结果分类

| 结果 | 含义 |
|---|---|
| `human` | 到达真人并交接 |
| `verification_handoff` | 遇到身份核验，安全交接 |
| `ended` | 通话结束 |
| `max_steps` | 超过步数上限（防死循环） |
| `incomplete` | 其他未完成情况 |

## 平台支持与 iOS

- **Android（首发）**：在自己的手机和号码上运行，App 负责拨号、免提、ASR/TTS、DTMF、通知接管。免费，但受机型/ROM 的通话音频限制。
- **iOS（延期，云端模式）**：iOS 不允许第三方 App 读取蜂窝通话音频、发送通话中 DTMF，也不允许跨 App 自动点按，所以"在手机上自动导航"的免费模式在 iOS 上不可行。可行路径是云端桥接：App 发起一通网络电话（WebRTC/SIP）到网关，由网关拨打商家；AI 在云端这通电话上导航，真人接起后把用户桥接进来。代价是需要云线路、按分钟计费，并处理电信合规；商家看到的是服务号码而不是用户号码。**本阶段先不做，Android V1 之后再排期。**
- 结论：Android 先做免费端侧模式；iOS 用付费云端模式覆盖，不影响分发，只是成本结构不同。

## 路线图

- [x] 决策核心 + 规则策略 + 模拟器 + 测试
- [x] LLM 策略（结构化输出 + 回退，默认智谱 GLM-4.7-Flash；真实 key 已验证）
- [x] 等待/排队/核验/真人事件与指标
- [x] 执行端 HTTP bridge + 协议
- [x] 进度摘要（bridge/CLI）
- [x] 运营商首发场景树
- [ ] Android 执行端（拨号/音频/ASR/TTS/DTMF/通知）
- [ ] 端侧 ASR（sherpa-onnx 中文流式模型 + 8kHz 重采样/准确率评测）
- [ ] 真实热线采集与评测集
- [ ] 音频级等待音乐/真人检测
- [ ] 接管 UI（摘要卡片/全屏通知）
- [ ] iOS 云端模式（WebRTC/SIP + 合规，本阶段延期）
- [ ] 可选云端模式（SIP/CPaaS）

## 与 FlashPhone 的关系

执行端计划基于 [FlashPhone](https://github.com/DzsGatsby/FlashPhone)（Apache-2.0）的 fork：<https://github.com/ningbojian/FlashPhone>。已确定走**薄壳 + 独立仓库**路线：Android 执行端放独立仓库（建议名 `AutoIVRTel-Android`），只复用其通话/音频/DTMF/通知能力；本项目聚焦 IVR 导航策略、评估与交接闭环。复用代码时保留 Apache-2.0 归属与 NOTICE；上游通用改进以小型 PR 回馈。

## 文档

- [docs/bridge-protocol.md](docs/bridge-protocol.md) — 执行端与决策端的 HTTP 协议
- [docs/android-executor.md](docs/android-executor.md) — Android 执行端实现方案（含 ASR/TTS、iOS 云端模式）
- [REVIEW.md](REVIEW.md) — 2026-12-11 验收记录与待定事项

## 参考

- 智谱模型概览（免费模型列表）：<https://docs.bigmodel.cn/cn/guide/start/model-overview>
- 智谱 API 定价（ASR/TTS）：<https://docs.bigmodel.cn/cn/guide/start/pricing>
- 智谱 OpenAI 兼容接口：<https://docs.bigmodel.cn/cn/guide/develop/openai/introduction>

## License

Apache-2.0
