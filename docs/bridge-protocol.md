# Bridge Protocol（执行端 ⇄ 决策端）

文本协议：手机端完成音频采集、ASR、TTS、DTMF；决策端只收发文本事件与动作。
默认地址 `http://127.0.0.1:8765`，无鉴权、无 TLS，仅限本机/可信局域网。

## 端点

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/health` | 健康检查，返回 `{"ok": true, "calls": N}` |
| POST | `/calls` | 创建通话会话，body `{"goal": "转人工"}` |
| POST | `/calls/{id}/events` | 推送一个事件，同步返回一个动作 |
| GET | `/calls/{id}` | 查询会话摘要 |
| DELETE | `/calls/{id}` | 结束并删除会话 |

创建会话：

```bash
curl -s -X POST http://127.0.0.1:8765/calls \
  -H 'Content-Type: application/json' \
  -d '{"goal":"转人工"}'
# 201 {"call_id":"...","goal":"转人工"}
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
#   "progress": {
#     "step": 1,
#     "outcome": "incomplete",
#     "summary": "正在按键导航（按 0）（第 1 步）",
#     "last_event": {"type": "prompt", "text": "查询请按1，转人工请按0"},
#     "last_action": {"type": "dtmf", "value": "0", "reason": "human option: 转人工"}
#   },
#   "summary": null
# }
```

## 事件

| type | 关键字段 | 说明 |
|---|---|---|
| `call_connected` | — | 电话已接通 |
| `ringback` | — | 回铃音 |
| `prompt` | `text`, `meta.options`, `meta.voice`, `meta.verification` | IVR 播报/菜单 |
| `hold_music` | — | 等待音乐 |
| `queue` | `text` | 排队播报 |
| `human` | `text` | 真人接听 |
| `user_takeover` | — | 用户主动接管 |
| `call_ended` | — | 通话结束 |

`meta.options` 形如 `[{"digit":"1","label":"查询"}]`。`meta.voice=true` 表示支持语音菜单；`meta.verification=true` 表示身份核验，策略会立即交接。

## 进度与摘要

每次推送事件都会返回 `progress`，用于执行端实时展示（状态条、通知、日志）：

| 字段 | 说明 |
|---|---|
| `step` | 当前是第几步决策 |
| `outcome` | `human` / `verification_handoff` / `ended` / `max_steps` / `incomplete`（进行中） |
| `summary` | 一句中文进度，例如“正在按键导航（按 0）（第 1 步）”“正在排队：您前面还有3位客户” |
| `last_event` | 最近一个事件 `{type, text}` |
| `last_action` | 最近一个动作 `{type, value, reason}` |

会话完成（`done=true`）时，响应里的 `summary` 是会话摘要对象，包含 `summary` 文本，例如：

```json
{
  "done": true,
  "summary": {
    "call_id": "...",
    "goal": "转人工",
    "steps": 7,
    "outcome": "human",
    "reached_human": true,
    "summary": "已到达真人客服，请接管。对方说：您好，很高兴为您服务。（第 7 步，约 20 秒）"
  }
}
```

`GET /calls/{id}` 也返回同样的摘要对象。执行端应在收到 `handoff` 时用 `summary` 弹全屏通知，让用户知道进行到哪一步、对方最后说了什么。

## 动作

| type | value | 执行端行为 |
|---|---|---|
| `wait` | — | 保持通话，继续听 |
| `dtmf` | 数字串 | 发送按键（无障碍点按拨号盘 / 带内音频） |
| `speak` | 简短中文 | TTS 播报，播报时暂停 ASR 防回声 |
| `request_human` | — | 尝试 0/人工键，或语音说“转人工” |
| `handoff` | — | 停止自动化，高优先级通知用户接管 |
| `end_call` | — | 挂断或停止 Agent |

## 约束

- 每个通话同一时刻只允许一个事件在处理；执行端应串行调用。
- 会话保存在进程内存，bridge 重启即丢失；不要用于公网多租户。
- 无鉴权。上局域网前必须加 token/反向代理，并限制来源 IP。
- 重试不保证幂等；动作超时未执行时，由执行端决定重发事件还是挂断。
- 音频链路（ASR 置信度、打断、静音超时）不在本协议内，由执行端负责。
