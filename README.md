# AutoIVRTel

> 替你拨号、听菜单、按键/说话、排队等待；真人客服接起后，把电话交给你。

开源的全自动 IVR 电话代办 Agent。目标不是陪聊，而是完成一条固定链路：**拨号 → 导航/分流 → 排队等待 → 到达人工坐席 → 通知用户接管**。

当前状态：Python 决策端可完整运行（规则 + LLM + 模拟器 + 评估 + 执行端 HTTP bridge）；**Android 执行端尚未实现**，方案见 [docs/android-executor.md](docs/android-executor.md)。验收记录、待定事项和已知限制见 [REVIEW.md](REVIEW.md)。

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
                        │ HTTP JSON（文本事件/动作）
┌───────────────────────▼─────────────────────────────┐
│ Python 决策端                                        │
│  事件 → 策略（规则/LLM）→ 动作 → 日志/指标           │
│  模拟器（离线评测）· 评估器 · bridge                 │
└─────────────────────────────────────────────────────┘
```

- 手机端负责音频与执行；Python 只做决策，便于离线测试和替换模型。
- 事件：`call_connected` / `ringback` / `prompt` / `hold_music` / `queue` / `human` / `user_takeover` / `call_ended`。
- 动作：`wait` / `dtmf` / `speak` / `request_human` / `handoff` / `end_call`。

## 快速开始

要求 Python ≥ 3.10，零运行时依赖。

```bash
python -m agent                          # 内置银行树，规则策略
python -m agent --tree agent/trees/voice_carrier.json
python -m agent --json                   # JSON 决策日志
python -m unittest discover -s tests -v  # 19 个离线测试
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
| identity_check | verification_handoff | 2 | 6.2 | identity verification required |
...
到达真人 4/5，平均步数 5.6，平均模拟时长 14.6s
```

### LLM 策略（OpenAI 兼容接口，默认关闭）

```bash
# Git Bash
export LLM_API_KEY=...
export LLM_BASE_URL=https://api.deepseek.com/v1
export LLM_MODEL=deepseek-chat

python -m agent --policy llm
python -m agent.evaluate --policy llm
```

PowerShell 用 `$env:LLM_API_KEY="..."`。`.env.example` 只是模板，本项目不会自动读取 `.env`。

LLM 只处理菜单事件；等待、身份核验、真人、挂断走确定性规则；调用失败自动回退规则策略。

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
  session.py     事件 → 策略 → 动作，日志与结果分类
  bridge.py      执行端 HTTP bridge
  evaluate.py    全场景评估
  trees/         5 棵示例 IVR 树（虚构菜单）
tests/           19 个离线测试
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

## 路线图

- [x] 决策核心 + 规则策略 + 模拟器 + 测试
- [x] LLM 策略（结构化输出 + 回退）
- [x] 等待/排队/核验/真人事件与指标
- [x] 执行端 HTTP bridge + 协议
- [ ] Android 执行端（拨号/音频/ASR/TTS/DTMF/通知）
- [ ] 真实热线采集与评测集
- [ ] 音频级等待音乐/真人检测
- [ ] 用户接管摘要与 UI
- [ ] 可选云端模式（SIP/CPaaS）

## 与 FlashPhone 的关系

执行端计划基于 [FlashPhone](https://github.com/DzsGatsby/FlashPhone)（Apache-2.0）的 fork：<https://github.com/ningbojian/FlashPhone>。本项目聚焦 IVR 导航策略、评估与交接闭环；复用其通话/音频/DTMF/通知能力时保留 Apache-2.0 归属与 NOTICE。上游通用改进以小型 PR 回馈。

## 文档

- [docs/bridge-protocol.md](docs/bridge-protocol.md) — 执行端与决策端的 HTTP 协议
- [docs/android-executor.md](docs/android-executor.md) — Android 执行端实现方案
- [REVIEW.md](REVIEW.md) — 2026-12-11 验收记录与待定事项

## License

Apache-2.0
