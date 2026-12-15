# AutoIVRTel
<!-- profile-agent:readme:start -->
🇨🇳 [中文](README.md) · 🇺🇸 [English](README.en.md)
# AutoIVRTel

> 替你拨号、听菜单、按键/说话、排队等待；先查话费/流量/套餐，再决定要不要转人工。

开源的全自动 IVR 电话代办 Agent。目标不是陪聊，而是完成用户委托的目标：**拨号 → 导航/分流 → 查询结果或排队 → 带回答案 / 到达人工 → 通知用户接管**。查询类目标（话费、流量、套餐、账单）直接带回结果；转人工目标到达真人后交接。目标可以是有序链，例如“查话费 → 转人工”“查话费 → 查流量 → 转人工”。

当前状态：Python 决策端可完整运行（规则 + LLM + 模拟器 + 评估 + 执行端 HTTP bridge + 实时进度摘要）；LLM 策略默认使用智谱免费文本模型 **GLM-4.7-Flash**，已用真实 key 跑通，过载时自动回退 `glm-4.5-flash` / `glm-4-flash-250414`。目标已泛化为**转人工 / 查话费 / 查流量 / 查套餐 / 查账单**，并支持**有序目标链**（查询结果出来后继续下一个目标，人工放最后）。**Android V0 通话副驾已实现**（独立仓库 [AutoIVRTel-Android](https://github.com/ningbojian/AutoIVRTel-Android)：拨号/免提/系统 ASR/提示/通知，内置模拟通话与语音模拟），方案见 [docs/android-executor.md](docs/android-executor.md)；V1 语音方案已确定为**端侧 sherpa-onnx ASR + 系统 TTS**。Android 端模拟通话的菜单脚本在 Python 侧有离线镜像用例（运营商查话费→转人工、查话费→查流量、银行查账单→转人工、身份核验立即交接），不装 App 也能回归这些场景。验收记录、待定事项和已知限制见 [REVIEW.md](REVIEW.md)。

## 为什么做

- 打客服要在菜单里反复按键、听等待音乐、盯着人工接入，耐心很快耗尽。
- 现有 AI 通话产品多是“对话代理”，替你和对方聊；本项目是“注意力代理”：能自助办完的直接把结果带回来，必须人工的把你送到真人面前。
- 运行在用户自己的手机和号码上：商家看到的是用户本人的号码，能真正完成预约/订座，而不只是信息查询。

## 边界

MVP 做：查询类目标（话费/流量/套餐/账单）+ 转人工 + 有序目标链 + 通知/交接。

不做：付款、下单、输入密码/验证码/身份证/银行卡号、冒充用户、批量外呼。
用户主动发起；身份核验环节立即交接；录音默认本地加密、双方告知（执行端实现）。

## 架构

```
┌────────────── Android 执行端（V0 通话副驾）─────────┐
│ 拨号/免提 · 系统 ASR · 提示/通知（自动 DTMF 在 V1） │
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
- 动作：`wait` / `dtmf` / `speak` / `request_human` / `handoff` / `report` / `end_call`。
- 目标：`handoff`（转人工）或 `query`（查话费/流量/套餐/账单等）；查询目标拿到 IVR 答案后返回 `report`。多个目标按顺序执行，人工目标必须放最后；查询后接不上人工时如实返回部分结果。

## 快速开始

要求 Python ≥ 3.10，零运行时依赖。

```bash
python -m agent                          # 默认目标：转人工
python -m agent --goal 查话费            # 查询类目标
python -m agent --goal 查流量
python -m agent --goal 查套餐
python -m agent --goal 查话费 --goal 转人工          # 目标链
python -m agent --goal "查话费 → 查流量 → 转人工"    # 也可用箭头写
python -m agent --tree agent/trees/bank.json --goal 查账单
python -m agent --tree agent/trees/voice_carrier.json --goal 查流量
python -m agent --json                   # JSON 决策日志 + 摘要
python -m unittest discover -s tests -v  # 全部离线测试（含模拟通话场景镜像）
```

评估所有场景（按目标链）：

```bash
python -m agent.evaluate --goal 查话费 --goal 转人工
python -m agent.evaluate --goal 查话费 --goal 转人工 --out reports/evaluation-chain.md
python -m agent.evaluate --goal 查话费
```

输出示例：

```
| IVR 树 | 目标 | 结果 | 目标达成 | 步数 | 模拟时长(s) | 关键动作 |
|---|---|---|---|---|---|---|
| bank | 查话费 | goal_reached | 是 | 4 | 16.9 | goal reached: 查话费 |
| carrier | 查话费 | goal_reached | 是 | 3 | 14.0 | goal reached: 查话费 |
| hold_long | 查话费 | human | 否 | 8 | 20.7 | human picked up |
...
目标达成 3/6（到达真人 2/6），平均步数 4.0，平均模拟时长 12.3s
```

目标链评估会多一列“目标状态”：

```
| carrier | 查话费 → 转人工 | 查话费=reached；转人工=reached | goal_reached | 是 | 10 | 34.2 | ... |
| hold_long | 查话费 → 转人工 | 查话费=unresolved；转人工=reached | partial | 否 | 8 | 20.7 | ... |
目标达成 3/6（到达真人 5/6），平均步数 7.0，平均模拟时长 20.2s
```

`--goal-kind` 可强制目标类型：`auto`（默认，按目标文本推断）/ `handoff` / `query`。例如“办理套餐”会被推断为需要人工，而“查套餐”是自助查询。强制类型只用于单目标；目标链里每个目标自动推断。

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
- LLM 只处理菜单事件；等待/转接/排队播报（如「正在为您转接，请稍候」）、身份核验、真人、查询结果、挂断走确定性规则；LLM 只能选按键/语音/请求人工/等待，不能自行结束通话或宣告完成；调用失败自动回退规则策略。
- 延迟优化（`--policy llm` 也生效）：明确菜单先走规则快路径（直接选人工入口，或唯一命中目标关键词的选项），不调用 LLM；相同目标+菜单+选项的 LLM 决策会缓存（上限 256 条，bridge 进程内跨会话共享）；只有歧义菜单和语音菜单才请求 LLM。
- LLM 有硬实时预算：单次请求默认 2.5s、一次决策（含备选模型回退）总预算默认 3.0s，可用 `LLM_TIMEOUT` / `LLM_TOTAL_TIMEOUT` 调整；超时会中止请求并回退规则策略，不会阻塞通话。bridge 每次响应带 `elapsed_ms` 和 `decision_source`（`rule` / `cache` / `llm` / `fallback` 等），方便端上统计延迟。
- LLM 提示里会带目标类型：`query` 优先自助查询入口，`handoff` 优先人工；没有明确查询信号时回退规则菜单顺序，避免模型猜错未标注的选项。
- 每次 LLM 决策都会传入当前活动目标（目标链中即正在处理的那一项），模型据此选择入口；模型在按键菜单上返回 `speak` 时会按选项文本映射为对应按键。
- 免费模型仍可能限流或下线，具体额度以智谱控制台为准。

实测（2026-12-12，`glm-4.7-flash` 过载时自动回退；连续调用也会退到 `glm-4-flash-250414`）：

```
python -m agent --policy llm
[00] prompt: 欢迎致电示例运营商……转人工请按0  -> dtmf 0
...
outcome=human reached_human=True steps=7 elapsed=19.9s

python -m agent --goal 查话费 --policy llm
[00] prompt: ……话费流量查询请按1……  -> dtmf 1
[01] prompt: 话费查询请按1……        -> dtmf 1
[02] prompt: 您当前话费余额为 58.30 元 -> report
已完成「查话费」：您当前话费余额为 58.30 元。（第 3 步，约 14 秒）

python -m agent --goal 查话费 --goal 转人工 --policy llm
[02] 您当前话费余额为 58.30 元 -> report
[03] 话费查询请按1，流量查询请按2，套餐查询请按3，转人工请按0 -> dtmf 0
...
已完成全部目标：「查话费」您当前话费余额为 58.30 元；已到达真人客服，请接管。（第 10 步，约 34 秒）
```

### ASR 和 TTS 是什么

- **ASR**（语音识别）：把电话里听到的语音转成文字，决策端才能“看懂”菜单。
- **TTS**（语音合成）：把“转人工”这类短句说出来，用于语音导航。

它们和 LLM 是三类不同的模型。按你的选择，V1 采用 **端侧 sherpa-onnx ASR + 系统自带 TTS**：通话音频不离开手机、没有按分钟计的云端费用，可离线运行。代价是 APK 要带运行时和小型中文模型（可内置或首次下载）、占 CPU/电量，且 8kHz 窄带通话音频需要重采样和准确率实测。智谱 GLM-ASR-2512（约 0.012 元/分钟）保留为可选的云端高准确率模式，GLM-TTS（2 元/万字符）不是 V1 必需。详见 [docs/android-executor.md](docs/android-executor.md)。

注意：sherpa-onnx 不是单独安装的 App，而是“运行时库 + 模型文件”，会随我们的 App 打进 APK 或首次启动下载；用户只装我们的 App。具体见执行端文档的“端侧 ASR 的打包形态”。

### 执行端 bridge

```bash
python -m agent.bridge --port 8765

# 目标链：先查话费，再转人工
curl -s -X POST http://127.0.0.1:8765/calls \
  -H 'Content-Type: application/json' \
  -d '{"goals":["查话费","转人工"]}'

curl -s -X POST http://127.0.0.1:8765/calls/<call_id>/events \
  -H 'Content-Type: application/json' \
  -d '{"type":"prompt","text":"话费流量查询请按1，转人工请按0","meta":{"options":[{"digit":"1","label":"话费查询"},{"digit":"0","label":"转人工"}]}}'
```

完整协议见 [docs/bridge-protocol.md](docs/bridge-protocol.md)。

### 语音任务入口（先说话，再拨号）

`POST /intake` 把用户自然语言转成有序目标：意图明确就直接 ready；缺信息就用带编号的追问/选项让用户显式选择；高风险操作必须确认。

```bash
curl -s -X POST http://127.0.0.1:8765/intake \
  -H 'Content-Type: application/json' \
  -d '{"text":"帮我查流量"}'
# {"intake_id":"...","reply":"您想查哪个月的流量？1 当月，2 上月。","options":[...],
#  "intents":["查流量"],"goals":[],"missing_slots":["month"],"ready":false,...}

curl -s -X POST http://127.0.0.1:8765/intake \
  -H 'Content-Type: application/json' \
  -d '{"intake_id":"...","text":"当月"}'
# {"ready":true,"goals":["查流量"],"summary":"查流量",...}
```

- 支持：`查话费` / `查套餐`（立即 ready）、`查流量` / `查账单`（追问月份）、`转人工`、链式说法（如`查话费然后转人工`）、`取消套餐` 等高风险操作（追问业务对象 + 明确确认，确认后只转人工）。
- `ready=true` 后把 `goals` 传给 `POST /calls` 即可开始通话。`POST /calls` 直接传目标的方式仍然可用。
- Android App 的主界面已接入这个接口：TTS 播报回复、麦克风语音输入、编号选项按钮；识别到目标后自动填入通话目标。

每次推送事件都会返回 `progress`，可以直接显示给用户：

```json
{
  "action": {"type": "dtmf", "value": "1", "reason": "query option: 话费查询"},
  "done": false,
  "progress": {
    "step": 1,
    "outcome": "incomplete",
    "summary": "正在按键导航（按 1）（第 1 步）",
    "goal": "查话费 → 转人工",
    "goal_kind": "mixed",
    "active_goal": "查话费",
    "active_goal_kind": "query",
    "goal_reached": false,
    "result": null,
    "goals": [
      {"description": "查话费", "kind": "query", "status": "pending", "result": null},
      {"description": "转人工", "kind": "handoff", "status": "pending", "result": null}
    ],
    "last_event": {"type": "prompt", "text": "话费流量查询请按 1，转人工请按 0"},
    "last_action": {"type": "dtmf", "value": "1", "reason": "query option: 话费查询"}
  },
  "summary": null
}
```

查到结果时，执行端推送 `meta.goal_reached=true` 和 `meta.answer`，决策端返回 `report`。单目标会 `done=true`；目标链会 `done=false`，`progress.active_goal` 切到下一项，`progress.goals` 里第一项变成 `reached`，直到最后一项完成才结束。摘要里带 `result` 和“已完成「查话费」：……”；转人工目标仍然返回 `handoff`，摘要里是“已到达真人客服，请接管……”。执行端用 `summary` 做通知和接管/结果页，不再是黑盒。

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
  intake.py      自然语言意图对话/槽位补全/高风险确认（语音任务入口）
  llm.py         OpenAI 兼容客户端与 JSON 动作解析
  simulator.py   JSON IVR 树模拟器（菜单/核验/结果/等待/排队/真人）
  session.py     事件 → 策略 → 动作，日志/结果分类/进度摘要
  bridge.py      执行端 HTTP bridge
  evaluate.py    全场景评估
  trees/         6 棵示例 IVR 树（虚构菜单，默认运营商）
tests/           离线测试（含 Android 模拟通话脚本的镜像用例）
docs/            执行端方案与 bridge 协议
REVIEW.md        验收记录：决定、疑问、限制
```

## 结果分类

| 结果 | 含义 |
|---|---|
| `goal_reached` | 全部目标完成（查询拿到结果；目标链的最后一项也完成） |
| `human` | 到达真人并交接；单查询目标会标记 `goal_reached=false` |
| `partial` | 目标链部分完成，例如查到话费但没接上人工；`goals` 里能看到每项状态 |
| `verification_handoff` | 遇到身份核验，安全交接 |
| `ended` | 通话结束 |
| `max_steps` | 超过步数上限（防死循环） |
| `incomplete` | 其他未完成情况 |

CLI 退出码以 `goal_reached` 为准：全部目标完成返回 0，否则返回 1。

## 平台支持与 iOS

- **Android（首发）**：在自己的手机和号码上运行，App 负责拨号、免提、ASR/TTS、DTMF、通知接管。免费，但受机型/ROM 的通话音频限制。
- **iOS（延期，云端模式）**：iOS 不允许第三方 App 读取蜂窝通话音频、发送通话中 DTMF，也不允许跨 App 自动点按，所以"在手机上自动导航"的免费模式在 iOS 上不可行。可行路径是云端桥接：App 发起一通网络电话（WebRTC/SIP）到网关，由网关拨打商家；AI 在云端这通电话上导航，真人接起后把用户桥接进来。代价是需要云线路、按分钟计费，并处理电信合规；商家看到的是服务号码而不是用户号码。**本阶段先不做，Android V1 之后再排期。**
- 结论：Android 先做免费端侧模式；iOS 用付费云端模式覆盖，不影响分发，只是成本结构不同。

## 路线图

- [x] 决策核心 + 规则策略 + 模拟器 + 测试
- [x] 泛化目标：转人工 / 查话费 / 查流量 / 查套餐 / 查账单，`report` 带回结果
- [x] 有序目标链：查话费 → 转人工 / 查话费 → 查流量，部分成功如实汇报
- [x] LLM 策略（结构化输出 + 回退，默认智谱 GLM-4.7-Flash；真实 key 已验证）
- [x] 等待/排队/核验/真人事件与指标
- [x] 执行端 HTTP bridge + 协议
- [x] 进度摘要（bridge/CLI）
- [x] 运营商首发场景树
- [x] Android V0 通话副驾（拨号/免提/系统 ASR/提示/通知，独立仓库；含模拟通话与语音模拟）
- [ ] Android V1 执行端（端上 ASR/TTS、自动 DTMF、通知接管）
- [ ] 端侧 ASR（sherpa-onnx 中文流式模型 + 8kHz 重采样/准确率评测）
- [ ] 真实热线采集与评测集
- [ ] 音频级等待音乐/真人检测
- [ ] 接管 UI（摘要卡片/全屏通知）
- [ ] iOS 云端模式（WebRTC/SIP + 合规，本阶段延期）
- [ ] 可选云端模式（SIP/CPaaS）

## 与 FlashPhone 的关系

执行端基于 [FlashPhone](https://github.com/DzsGatsby/FlashPhone)（Apache-2.0）的 fork 做参考：<https://github.com/ningbojian/FlashPhone>。已确定走**薄壳 + 独立仓库**路线：Android 执行端在 <https://github.com/ningbojian/AutoIVRTel-Android>，V0 已实现拨号/免提/系统 ASR/提示/通知，后续复用其通话/音频/DTMF/通知能力；本项目聚焦 IVR 导航策略、评估与交接闭环。复用代码时保留 Apache-2.0 归属与 NOTICE；上游通用改进以小型 PR 回馈。

## 文档

- [docs/bridge-protocol.md](docs/bridge-protocol.md) — 执行端与决策端的 HTTP 协议
- [docs/android-executor.md](docs/android-executor.md) — Android 执行端实现方案（含 ASR/TTS、iOS 云端模式）
- [reports/evaluation-chain.md](reports/evaluation-chain.md) — “查话费 → 转人工”目标链评估
- [REVIEW.md](REVIEW.md) — 2026-12-12 验收记录与待定事项

## 参考

- 智谱模型概览（免费模型列表）：<https://docs.bigmodel.cn/cn/guide/start/model-overview>
- 智谱 API 定价（ASR/TTS）：<https://docs.bigmodel.cn/cn/guide/start/pricing>
- 智谱 OpenAI 兼容接口：<https://docs.bigmodel.cn/cn/guide/develop/openai/introduction>

## License

Apache-2.0
<!-- profile-agent:readme:end -->

> 替你拨号、听菜单、按键/说话、排队等待；先查话费/流量/套餐，再决定要不要转人工。

开源的全自动 IVR 电话代办 Agent。目标不是陪聊，而是完成用户委托的目标：**拨号 → 导航/分流 → 查询结果或排队 → 带回答案 / 到达人工 → 通知用户接管**。查询类目标（话费、流量、套餐、账单）直接带回结果；转人工目标到达真人后交接。目标可以是有序链，例如“查话费 → 转人工”“查话费 → 查流量 → 转人工”。

当前状态：Python 决策端可完整运行（规则 + LLM + 模拟器 + 评估 + 执行端 HTTP bridge + 实时进度摘要）；LLM 策略默认使用智谱免费文本模型 **GLM-4.7-Flash**，已用真实 key 跑通，过载时自动回退 `glm-4.5-flash` / `glm-4-flash-250414`。目标已泛化为**转人工 / 查话费 / 查流量 / 查套餐 / 查账单**，并支持**有序目标链**（查询结果出来后继续下一个目标，人工放最后）。**Android V0 通话副驾已实现**（独立仓库 [AutoIVRTel-Android](https://github.com/ningbojian/AutoIVRTel-Android)：拨号/免提/系统 ASR/提示/通知，内置模拟通话与语音模拟），方案见 [docs/android-executor.md](docs/android-executor.md)；V1 语音方案已确定为**端侧 sherpa-onnx ASR + 系统 TTS**。验收记录、待定事项和已知限制见 [REVIEW.md](REVIEW.md)。

## 为什么做

- 打客服要在菜单里反复按键、听等待音乐、盯着人工接入，耐心很快耗尽。
- 现有 AI 通话产品多是"对话代理"，替你和对方聊；本项目是"注意力代理"：能自助办完的直接把结果带回来，必须人工的把你送到真人面前。
- 运行在用户自己的手机和号码上：商家看到的是用户本人的号码，能真正完成预约/订座，而不只是信息查询。

## 边界

MVP 做：查询类目标（话费/流量/套餐/账单）+ 转人工 + 有序目标链 + 通知/交接。

不做：付款、下单、输入密码/验证码/身份证/银行卡号、冒充用户、批量外呼。
用户主动发起；身份核验环节立即交接；录音默认本地加密、双方告知（执行端实现）。

## 架构

```
┌────────────── Android 执行端（V0 通话副驾）─────────┐
│ 拨号/免提 · 系统 ASR · 提示/通知（自动 DTMF 在 V1） │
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
- 动作：`wait` / `dtmf` / `speak` / `request_human` / `handoff` / `report` / `end_call`。
- 目标：`handoff`（转人工）或 `query`（查话费/流量/套餐/账单等）；查询目标拿到 IVR 答案后返回 `report`。多个目标按顺序执行，人工目标必须放最后；查询后接不上人工时如实返回部分结果。

## 快速开始

要求 Python ≥ 3.10，零运行时依赖。

```bash
python -m agent                          # 默认目标：转人工
python -m agent --goal 查话费            # 查询类目标
python -m agent --goal 查流量
python -m agent --goal 查套餐
python -m agent --goal 查话费 --goal 转人工          # 目标链
python -m agent --goal "查话费 → 查流量 → 转人工"    # 也可用箭头写
python -m agent --tree agent/trees/bank.json --goal 查账单
python -m agent --tree agent/trees/voice_carrier.json --goal 查流量
python -m agent --json                   # JSON 决策日志 + 摘要
python -m unittest discover -s tests -v  # 109 个离线测试
```

评估所有场景（按目标链）：

```bash
python -m agent.evaluate --goal 查话费 --goal 转人工
python -m agent.evaluate --goal 查话费 --goal 转人工 --out reports/evaluation-chain.md
python -m agent.evaluate --goal 查话费
```

输出示例：

```
| IVR 树 | 目标 | 结果 | 目标达成 | 步数 | 模拟时长(s) | 关键动作 |
|---|---|---|---|---|---|---|
| bank | 查话费 | goal_reached | 是 | 4 | 16.9 | goal reached: 查话费 |
| carrier | 查话费 | goal_reached | 是 | 3 | 14.0 | goal reached: 查话费 |
| hold_long | 查话费 | human | 否 | 8 | 20.7 | human picked up |
...
目标达成 3/6（到达真人 2/6），平均步数 4.0，平均模拟时长 12.3s
```

目标链评估会多一列“目标状态”：

```
| carrier | 查话费 → 转人工 | 查话费=reached；转人工=reached | goal_reached | 是 | 10 | 34.2 | ... |
| hold_long | 查话费 → 转人工 | 查话费=unresolved；转人工=reached | partial | 否 | 8 | 20.7 | ... |
目标达成 3/6（到达真人 5/6），平均步数 7.0，平均模拟时长 20.2s
```

`--goal-kind` 可强制目标类型：`auto`（默认，按目标文本推断）/ `handoff` / `query`。例如“办理套餐”会被推断为需要人工，而“查套餐”是自助查询。强制类型只用于单目标；目标链里每个目标自动推断。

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
- LLM 只处理菜单事件；等待/转接/排队播报（如「正在为您转接，请稍候」）、身份核验、真人、查询结果、挂断走确定性规则；LLM 只能选按键/语音/请求人工/等待，不能自行结束通话或宣告完成；调用失败自动回退规则策略。
- 延迟优化（`--policy llm` 也生效）：明确菜单先走规则快路径（直接选人工入口，或唯一命中目标关键词的选项），不调用 LLM；相同目标+菜单+选项的 LLM 决策会缓存（上限 256 条，bridge 进程内跨会话共享）；只有歧义菜单和语音菜单才请求 LLM。
- LLM 有硬实时预算：单次请求默认 2.5s、一次决策（含备选模型回退）总预算默认 3.0s，可用 `LLM_TIMEOUT` / `LLM_TOTAL_TIMEOUT` 调整；超时会中止请求并回退规则策略，不会阻塞通话。bridge 每次响应带 `elapsed_ms` 和 `decision_source`（`rule` / `cache` / `llm` / `fallback` 等），方便端上统计延迟。
- LLM 提示里会带目标类型：`query` 优先自助查询入口，`handoff` 优先人工；没有明确查询信号时回退规则菜单顺序，避免模型猜错未标注的选项。
- 免费模型仍可能限流或下线，具体额度以智谱控制台为准。

实测（2026-12-12，`glm-4.7-flash` 过载时自动回退；连续调用也会退到 `glm-4-flash-250414`）：

```
python -m agent --policy llm
[00] prompt: 欢迎致电示例运营商……转人工请按0  -> dtmf 0
...
outcome=human reached_human=True steps=7 elapsed=19.9s

python -m agent --goal 查话费 --policy llm
[00] prompt: ……话费流量查询请按1……  -> dtmf 1
[01] prompt: 话费查询请按1……        -> dtmf 1
[02] prompt: 您当前话费余额为 58.30 元 -> report
已完成「查话费」：您当前话费余额为 58.30 元。（第 3 步，约 14 秒）

python -m agent --goal 查话费 --goal 转人工 --policy llm
[02] 您当前话费余额为 58.30 元 -> report
[03] 话费查询请按1，流量查询请按2，套餐查询请按3，转人工请按0 -> dtmf 0
...
已完成全部目标：「查话费」您当前话费余额为 58.30 元；已到达真人客服，请接管。（第 10 步，约 34 秒）
```

### ASR 和 TTS 是什么

- **ASR**（语音识别）：把电话里听到的语音转成文字，决策端才能"看懂"菜单。
- **TTS**（语音合成）：把"转人工"这类短句说出来，用于语音导航。

它们和 LLM 是三类不同的模型。按你的选择，V1 采用 **端侧 sherpa-onnx ASR + 系统自带 TTS**：通话音频不离开手机、没有按分钟计的云端费用，可离线运行。代价是 APK 要带运行时和小型中文模型（可内置或首次下载）、占 CPU/电量，且 8kHz 窄带通话音频需要重采样和准确率实测。智谱 GLM-ASR-2512（约 0.012 元/分钟）保留为可选的云端高准确率模式，GLM-TTS（2 元/万字符）不是 V1 必需。详见 [docs/android-executor.md](docs/android-executor.md)。

注意：sherpa-onnx 不是单独安装的 App，而是"运行时库 + 模型文件"，会随我们的 App 打进 APK 或首次启动下载；用户只装我们的 App。具体见执行端文档的"端侧 ASR 的打包形态"。

### 执行端 bridge

```bash
python -m agent.bridge --port 8765

# 目标链：先查话费，再转人工
curl -s -X POST http://127.0.0.1:8765/calls \
  -H 'Content-Type: application/json' \
  -d '{"goals":["查话费","转人工"]}'

curl -s -X POST http://127.0.0.1:8765/calls/<call_id>/events \
  -H 'Content-Type: application/json' \
  -d '{"type":"prompt","text":"话费流量查询请按1，转人工请按0","meta":{"options":[{"digit":"1","label":"话费查询"},{"digit":"0","label":"转人工"}]}}'
```

完整协议见 [docs/bridge-protocol.md](docs/bridge-protocol.md)。

### 语音任务入口（先说话，再拨号）

`POST /intake` 把用户自然语言转成有序目标：意图明确就直接 ready；缺信息就用带编号的追问/选项让用户显式选择；高风险操作必须确认。

```bash
curl -s -X POST http://127.0.0.1:8765/intake \
  -H 'Content-Type: application/json' \
  -d '{"text":"帮我查流量"}'
# {"intake_id":"...","reply":"您想查哪个月的流量？1 当月，2 上月。","options":[...],
#  "intents":["查流量"],"goals":[],"missing_slots":["month"],"ready":false,...}

curl -s -X POST http://127.0.0.1:8765/intake \
  -H 'Content-Type: application/json' \
  -d '{"intake_id":"...","text":"当月"}'
# {"ready":true,"goals":["查流量"],"summary":"查流量",...}
```

- 支持：`查话费` / `查套餐`（立即 ready）、`查流量` / `查账单`（追问月份）、`转人工`、链式说法（如`查话费然后转人工`）、`取消套餐` 等高风险操作（追问业务对象 + 明确确认，确认后只转人工）。
- `ready=true` 后把 `goals` 传给 `POST /calls` 即可开始通话。`POST /calls` 直接传目标的方式仍然可用。
- Android App 的主界面已接入这个接口：TTS 播报回复、麦克风语音输入、编号选项按钮；识别到目标后自动填入通话目标。

每次推送事件都会返回 `progress`，可以直接显示给用户：

```json
{
  "action": {"type": "dtmf", "value": "1", "reason": "query option: 话费查询"},
  "done": false,
  "progress": {
    "step": 1,
    "outcome": "incomplete",
    "summary": "正在按键导航（按 1）（第 1 步）",
    "goal": "查话费 → 转人工",
    "goal_kind": "mixed",
    "active_goal": "查话费",
    "active_goal_kind": "query",
    "goal_reached": false,
    "result": null,
    "goals": [
      {"description": "查话费", "kind": "query", "status": "pending", "result": null},
      {"description": "转人工", "kind": "handoff", "status": "pending", "result": null}
    ],
    "last_event": {"type": "prompt", "text": "话费流量查询请按 1，转人工请按 0"},
    "last_action": {"type": "dtmf", "value": "1", "reason": "query option: 话费查询"}
  },
  "summary": null
}
```

查到结果时，执行端推送 `meta.goal_reached=true` 和 `meta.answer`，决策端返回 `report`。单目标会 `done=true`；目标链会 `done=false`，`progress.active_goal` 切到下一项，`progress.goals` 里第一项变成 `reached`，直到最后一项完成才结束。摘要里带 `result` 和“已完成「查话费」：……”；转人工目标仍然返回 `handoff`，摘要里是“已到达真人客服，请接管……”。执行端用 `summary` 做通知和接管/结果页，不再是黑盒。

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
  intake.py      自然语言意图对话/槽位补全/高风险确认（语音任务入口）
  llm.py         OpenAI 兼容客户端与 JSON 动作解析
  simulator.py   JSON IVR 树模拟器（菜单/核验/结果/等待/排队/真人）
  session.py     事件 → 策略 → 动作，日志/结果分类/进度摘要
  bridge.py      执行端 HTTP bridge
  evaluate.py    全场景评估
  trees/         6 棵示例 IVR 树（虚构菜单，默认运营商）
tests/           109 个离线测试
docs/            执行端方案与 bridge 协议
REVIEW.md        验收记录：决定、疑问、限制
```

## 结果分类

| 结果 | 含义 |
|---|---|
| `goal_reached` | 全部目标完成（查询拿到结果；目标链的最后一项也完成） |
| `human` | 到达真人并交接；单查询目标会标记 `goal_reached=false` |
| `partial` | 目标链部分完成，例如查到话费但没接上人工；`goals` 里能看到每项状态 |
| `verification_handoff` | 遇到身份核验，安全交接 |
| `ended` | 通话结束 |
| `max_steps` | 超过步数上限（防死循环） |
| `incomplete` | 其他未完成情况 |

CLI 退出码以 `goal_reached` 为准：全部目标完成返回 0，否则返回 1。

## 平台支持与 iOS

- **Android（首发）**：在自己的手机和号码上运行，App 负责拨号、免提、ASR/TTS、DTMF、通知接管。免费，但受机型/ROM 的通话音频限制。
- **iOS（延期，云端模式）**：iOS 不允许第三方 App 读取蜂窝通话音频、发送通话中 DTMF，也不允许跨 App 自动点按，所以"在手机上自动导航"的免费模式在 iOS 上不可行。可行路径是云端桥接：App 发起一通网络电话（WebRTC/SIP）到网关，由网关拨打商家；AI 在云端这通电话上导航，真人接起后把用户桥接进来。代价是需要云线路、按分钟计费，并处理电信合规；商家看到的是服务号码而不是用户号码。**本阶段先不做，Android V1 之后再排期。**
- 结论：Android 先做免费端侧模式；iOS 用付费云端模式覆盖，不影响分发，只是成本结构不同。

## 路线图

- [x] 决策核心 + 规则策略 + 模拟器 + 测试
- [x] 泛化目标：转人工 / 查话费 / 查流量 / 查套餐 / 查账单，`report` 带回结果
- [x] 有序目标链：查话费 → 转人工 / 查话费 → 查流量，部分成功如实汇报
- [x] LLM 策略（结构化输出 + 回退，默认智谱 GLM-4.7-Flash；真实 key 已验证）
- [x] 等待/排队/核验/真人事件与指标
- [x] 执行端 HTTP bridge + 协议
- [x] 进度摘要（bridge/CLI）
- [x] 运营商首发场景树
- [x] Android V0 通话副驾（拨号/免提/系统 ASR/提示/通知，独立仓库；含模拟通话与语音模拟）
- [ ] Android V1 执行端（端上 ASR/TTS、自动 DTMF、通知接管）
- [ ] 端侧 ASR（sherpa-onnx 中文流式模型 + 8kHz 重采样/准确率评测）
- [ ] 真实热线采集与评测集
- [ ] 音频级等待音乐/真人检测
- [ ] 接管 UI（摘要卡片/全屏通知）
- [ ] iOS 云端模式（WebRTC/SIP + 合规，本阶段延期）
- [ ] 可选云端模式（SIP/CPaaS）

## 与 FlashPhone 的关系

执行端基于 [FlashPhone](https://github.com/DzsGatsby/FlashPhone)（Apache-2.0）的 fork 做参考：<https://github.com/ningbojian/FlashPhone>。已确定走**薄壳 + 独立仓库**路线：Android 执行端在 <https://github.com/ningbojian/AutoIVRTel-Android>，V0 已实现拨号/免提/系统 ASR/提示/通知，后续复用其通话/音频/DTMF/通知能力；本项目聚焦 IVR 导航策略、评估与交接闭环。复用代码时保留 Apache-2.0 归属与 NOTICE；上游通用改进以小型 PR 回馈。

## 文档

- [docs/bridge-protocol.md](docs/bridge-protocol.md) — 执行端与决策端的 HTTP 协议
- [docs/android-executor.md](docs/android-executor.md) — Android 执行端实现方案（含 ASR/TTS、iOS 云端模式）
- [reports/evaluation-chain.md](reports/evaluation-chain.md) — “查话费 → 转人工”目标链评估
- [REVIEW.md](REVIEW.md) — 2026-12-12 验收记录与待定事项

## 参考

- 智谱模型概览（免费模型列表）：<https://docs.bigmodel.cn/cn/guide/start/model-overview>
- 智谱 API 定价（ASR/TTS）：<https://docs.bigmodel.cn/cn/guide/start/pricing>
- 智谱 OpenAI 兼容接口：<https://docs.bigmodel.cn/cn/guide/develop/openai/introduction>

## License

Apache-2.0
