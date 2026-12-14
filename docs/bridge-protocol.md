# Bridge Protocol（执行端 ⇄ 决策端）

文本协议：手机端完成音频采集、ASR、TTS、DTMF；决策端只收发文本事件与动作。
默认地址 `http://127.0.0.1:8765`，无鉴权、无 TLS，仅限本机/可信局域网。

## 端点

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/health` | 健康检查，返回 `{"ok": true, "calls": N}` |
| POST | `/intake` | 通话前的意图对话：发送用户自然语言，返回回复、编号选项和就绪后的 `goals` |
| DELETE | `/intake/{id}` | 删除意图对话会话 |
| POST | `/calls` | 创建通话会话，body `{"goal": "转人工", "goal_kind": "handoff"}` 或 `{"goals": ["查话费", "转人工"]}` |
| POST | `/calls/{id}/events` | 推送一个事件，同步返回一个动作 |
| GET | `/calls/{id}` | 查询会话摘要 |
| DELETE | `/calls/{id}` | 结束并删除会话 |

`goal_kind` 可选 `auto` / `handoff` / `query`；不传时按 `goal` 自动推断（查话费/流量/套餐等为 query，其余默认 handoff）。`goal_kind` 只用于单目标；目标链用 `goals` 数组按顺序执行，每个目标自动推断，人工目标放最后。

创建会话：

```bash
# 单目标
curl -s -X POST http://127.0.0.1:8765/calls \
  -H 'Content-Type: application/json' \
  -d '{"goal":"查话费","goal_kind":"query"}'
# 201 {"call_id":"...","goal":"查话费","goal_kind":"query","goals":["查话费"]}

# 目标链
curl -s -X POST http://127.0.0.1:8765/calls \
  -H 'Content-Type: application/json' \
  -d '{"goals":["查话费","转人工"]}'
# 201 {"call_id":"...","goal":"查话费 → 转人工","goal_kind":"mixed",
#      "goals":["查话费","转人工"]}
```

推送事件：

```bash
curl -s -X POST http://127.0.0.1:8765/calls/<call_id>/events \
  -H 'Content-Type: application/json' \
  -d '{
    "type": "prompt",
    "text": "查询请按1，转人工请按0",
    "meta": {"options": [{"digit": "0", "label": "转人工"}]}
  }'
# 200
# {
#   "action": {"type": "dtmf", "value": "0", "reason": "human option: 转人工"},
#   "done": false,
#   "elapsed_ms": 0.4,
#   "decision_source": "rule",
#   "progress": {
#     "step": 1,
#     "outcome": "incomplete",
#     "summary": "正在按键导航（按 0）（第 1 步）",
#     "goal": "转人工",
#     "goal_kind": "handoff",
#     "active_goal": "转人工",
#     "active_goal_kind": "handoff",
#     "goal_reached": false,
#     "result": null,
#     "goals": [
#       {"description": "转人工", "kind": "handoff", "status": "pending", "result": null}
#     ],
#     "last_event": {"type": "prompt", "text": "查询请按1，转人工请按0"},
#     "last_action": {"type": "dtmf", "value": "0", "reason": "human option: 转人工"}
#   },
#   "summary": null
# }
```

响应顶层的 `elapsed_ms` 是本次决策耗时（毫秒，bridge 内部从解析事件到产出动作，可直接用于端上延迟统计）；`decision_source` 是决策来源：`goal`（查询目标达成）/ `deterministic`（等待/核验/真人/挂断等确定性规则）/ `repeat`（菜单重复保护）/ `rule`（菜单规则或快路径）/ `cache`（LLM 决策缓存）/ `llm` / `fallback`（LLM 失败或超时后回退规则）。

## 意图对话（intake，通话前）

执行端可以先用 `/intake` 把用户自然语言转成有序目标；`ready=true` 时再把 `goals` 传给 `POST /calls`。首次请求不带 `intake_id` 会创建会话，后续请求带上返回的 `intake_id`。

```bash
curl -s -X POST http://127.0.0.1:8765/intake \
  -H 'Content-Type: application/json' \
  -d '{"text":"帮我查流量"}'
# 200 {
#   "intake_id": "abc123",
#   "reply": "您想查哪个月的流量？1 当月，2 上月。",
#   "options": [{"value": "当月", "label": "1 当月"}, {"value": "上月", "label": "2 上月"}],
#   "intents": ["查流量"],
#   "goals": [],
#   "filled_slots": {},
#   "missing_slots": ["month"],
#   "ready": false,
#   "risk": "low",
#   "requires_confirmation": false,
#   "expected_fields": ["剩余流量"],
#   "summary": ""
# }

curl -s -X POST http://127.0.0.1:8765/intake \
  -H 'Content-Type: application/json' \
  -d '{"intake_id":"abc123","text":"当月"}'
# 200 { "intake_id": "abc123", "reply": "好的，查流量。可以开始通话。",
#       "options": [], "intents": ["查流量"], "goals": ["查流量"],
#       "filled_slots": {"month": "当月"}, "missing_slots": [],
#       "ready": true, "risk": "low", "requires_confirmation": false,
#       "expected_fields": ["剩余流量"], "summary": "查流量" }
```

字段：

| 字段 | 说明 |
|---|---|
| `intake_id` | bridge 端对话会话 ID；同一对话后续请求原样带回 |
| `reply` | 给用户的回复（含编号选项，适合 TTS 播报和屏幕显示） |
| `options` | `[{"value","label"}]` 编号选项；用户可以说编号、标签或直接发 `value` 文本 |
| `intents` | 识别出的意图标签，例如 `["查话费","转人工"]` |
| `goals` | 就绪后可传给 `POST /calls` 的有序目标；未就绪为 `[]` |
| `filled_slots` / `missing_slots` | 已填/仍缺的槽位，例如 `month`、`confirmation`、`target` |
| `ready` | 是否可以开始通话 |
| `risk` | `low` / `high`；业务办理、取消、变更、投诉、充值等为 `high` |
| `requires_confirmation` | 高风险操作必须由用户明确确认（发送 `确认`/`取消` 或 `1`/`2`） |
| `expected_fields` | 期望从通话中拿到的结果字段，例如 `话费余额`、`剩余流量` |
| `summary` | 就绪时的人类可读计划摘要，例如 `查话费 → 转人工` |

当前支持的说法：

- 明确查询：`查话费`（无槽位，立即 ready）、`查套餐`（无槽位）、`查流量` / `查账单`（追问月份，支持`当月`、`上月`或`N月`）。
- 歧义输入：`帮我查一下` 等返回 5 个编号选项（查话费/查流量/查套餐/查账单/转人工）。
- 转人工：`转人工` 立即 ready；支持链式说法，如`查话费然后转人工`。
- 高风险操作：`取消套餐`、`办理流量包`等需要业务对象和明确确认；确认后 `goals` 只有 `["转人工"]`，由真人和用户完成最终办理，AI 不自行执行。
- 身份核验/密码/验证码仍按通话中规则处理，不在意图对话里收集。

对话会话保存在 bridge 进程内存，重启即丢失；不需要时可用 `DELETE /intake/{id}` 删除。`POST /calls` 仍然可以直接传 `goal`/`goals`，`/intake` 是可选的语音/文字入口。

## 事件

| type | 关键字段 | 说明 |
|---|---|---|
| `call_connected` | — | 电话已接通 |
| `ringback` | — | 回铃音 |
| `prompt` | `text`, `meta.options`, `meta.voice`, `meta.verification`, `meta.goal_reached`, `meta.answer` | IVR 播报/菜单/查询结果 |
| `hold_music` | — | 等待音乐 |
| `queue` | `text` | 排队播报 |
| `human` | `text` | 真人接听。执行端无法自动判断时（如 V0），由用户确认后发送 |
| `user_takeover` | — | 用户主动接管 |
| `call_ended` | — | 通话结束 |

`meta.options` 形如 `[{"digit":"1","label":"查询"}]`。执行端可以只发 `type` 和 `text`：bridge 会从中文播报里尝试解析「话费查询请按1」「按1查询话费」「1、话费查询」这类菜单，显式 `meta.options` 优先。`meta.voice=true` 表示支持语音菜单；`meta.verification=true` 表示身份核验，策略会立即交接。

查到结果时，执行端把 IVR 的答案放进 `meta.answer`，并置 `meta.goal_reached=true`；策略会返回 `report`。如果执行端只发文本，bridge 也会用目标关键词加金额/流量单位（如「余额为 58.30 元」「剩余 12.5GB」）尝试提取结果；显式 meta 更可靠。单目标时通话结束；目标链会继续下一项，执行端不要立即挂断。例如：

```json
{
  "type": "prompt",
  "text": "您当前话费余额为 58.30 元",
  "meta": {"goal_reached": true, "answer": "您当前话费余额为 58.30 元"}
}
```

## 进度与摘要

每次推送事件都会返回 `progress`，用于执行端实时展示（状态条、通知、日志）：

| 字段 | 说明 |
|---|---|
| `step` | 当前是第几步决策 |
| `outcome` | `goal_reached` / `human` / `partial` / `verification_handoff` / `ended` / `max_steps` / `incomplete`（进行中） |
| `summary` | 一句中文进度，例如“正在按键导航（按 0）（第 1 步）”“已完成「查话费」：……；正在继续「转人工」” |
| `goal` | 完整目标描述，例如“查话费 → 转人工” |
| `goal_kind` | `handoff` / `query` / `mixed`（目标链类型不同） |
| `active_goal` | 当前正在执行的目标，例如“转人工” |
| `active_goal_kind` | 当前目标的类型 `handoff` / `query` |
| `goal_reached` | 是否全部目标完成 |
| `result` | 已拿到的查询结果文本（目标链会累积）；未完成时为 `null` |
| `goals` | 每个目标的 `{description, kind, status, result}`；`status` 为 `pending` / `reached` / `unresolved` |
| `last_event` | 最近一个事件 `{type, text}` |
| `last_action` | 最近一个动作 `{type, value, reason}` |

会话完成（`done=true`）时，响应里的 `summary` 是会话摘要对象，包含 `summary` 文本。查询目标示例：

```json
{
  "done": true,
  "summary": {
    "call_id": "...",
    "goal": "查话费",
    "goal_kind": "query",
    "goal_reached": true,
    "goals": [
      {"description": "查话费", "kind": "query", "status": "reached", "result": "您当前话费余额为 58.30 元"}
    ],
    "result": "您当前话费余额为 58.30 元",
    "steps": 3,
    "outcome": "goal_reached",
    "reached_human": false,
    "summary": "已完成「查话费」：您当前话费余额为 58.30 元。（第 3 步，约 14 秒）"
  }
}
```

单目标转人工仍返回 `outcome="human"`、`reached_human=true`，`summary` 形如“已到达真人客服，请接管。对方说：您好，很高兴为您服务。（第 7 步，约 20 秒）”。

目标链全部完成时 `outcome="goal_reached"`，`goals` 每一项都是 `reached`：

```json
{
  "done": true,
  "summary": {
    "goal": "查话费 → 转人工",
    "goal_kind": "mixed",
    "goal_reached": true,
    "goals": [
      {"description": "查话费", "kind": "query", "status": "reached", "result": "您当前话费余额为 58.30 元"},
      {"description": "转人工", "kind": "handoff", "status": "reached", "result": null}
    ],
    "reached_human": true,
    "outcome": "goal_reached",
    "summary": "已完成全部目标：「查话费」您当前话费余额为 58.30 元；已到达真人客服，请接管。（第 10 步，约 34 秒）"
  }
}
```

查到结果但后续接不上人工时，返回 `outcome="partial"`、`goal_reached=false`，并在 `goals` 里标出哪一项 `unresolved`；摘要会明确说“未获取到结果 / 没有完成”，不会假装成功。

`GET /calls/{id}` 也返回同样的摘要对象。执行端应在收到 `handoff` 时用 `summary` 弹全屏通知，让用户知道进行到哪一步、对方最后说了什么；收到 `report` 时展示查询结果。单目标 `report` 后可以结束通话；目标链里 `report` 只表示当前目标完成，要继续等 `done=true` 再结束。

## 动作

| type | value | 执行端行为 |
|---|---|---|
| `wait` | — | 保持通话，继续听 |
| `dtmf` | 数字串 | 发送按键（无障碍点按拨号盘 / 带内音频） |
| `speak` | 简短中文 | TTS 播报，播报时暂停 ASR 防回声 |
| `request_human` | — | 尝试 0/人工键，或语音说“转人工” |
| `handoff` | — | 停止自动化，高优先级通知用户接管 |
| `report` | 查询结果文本 | 展示/播报结果；单目标结束通话，目标链继续下一项 |
| `end_call` | — | 挂断或停止 Agent |

## 延迟与实时预算

`--policy llm` 下 bridge 尽量不调用 LLM，避免把模型延迟带进通话：

- 查询结果（`report`）、身份核验、真人、挂断、用户接管，以及等待/转接/排队播报（如「正在为您转接，请稍候」「请勿挂机」）都走确定性规则，`decision_source` 为 `goal` 或 `deterministic`。
- 明确菜单走规则快路径（`rule`）：转人工目标优先直接选人工入口；只有唯一选项命中目标关键词时才直接按键；歧义菜单和语音菜单才交给 LLM。
- 相同目标 + 相同播报文本 + 相同选项的 LLM 决策会缓存（`cache`，上限 256 条，bridge 进程内跨会话共享），重复菜单不再请求模型。
- LLM 有硬实时预算：单次请求默认 2.5s、一次决策总预算默认 3.0s（含备选模型回退），可用环境变量 `LLM_TIMEOUT` / `LLM_TOTAL_TIMEOUT` 调整；超时或报错会中止请求并回退规则（`fallback`）。
- 规则策略（默认）不调用 LLM，决策耗时通常远小于 1ms。

## 约束

- 每个通话同一时刻只允许一个事件在处理；执行端应串行调用。
- 会话保存在进程内存，bridge 重启即丢失；不要用于公网多租户。
- 无鉴权。上局域网前必须加 token/反向代理，并限制来源 IP。
- 重试不保证幂等；动作超时未执行时，由执行端决定重发事件还是挂断。
- 音频链路（ASR 置信度、打断、静音超时）不在本协议内，由执行端负责。
