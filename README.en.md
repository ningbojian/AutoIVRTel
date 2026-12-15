# AutoIVRTel

🇨🇳 [中文](README.md) · 🇺🇸 [English](README.en.md)

> Dials for you, listens to menus, presses keys / speaks, waits in queue; checks balance/data/plan first, then decides whether a human is needed.

An open-source fully automated IVR calling agent. The goal is not chit-chat but completing the task you delegated: **dial → navigate/route → get the result or queue → bring back the answer / reach a human → notify you to take over**. Query goals (balance, data, plan, bill) bring the result back directly; handoff goals transfer you once a human answers. Goals can be an ordered chain such as “查话费 → 转人工” or “查话费 → 查流量 → 转人工”.

Status: the Python decision side runs end to end (rules + LLM + simulator + evaluation + executor HTTP bridge + live progress summary); the LLM policy defaults to Zhipu's free text model **GLM-4.7-Flash**, verified with a real key, and automatically falls back to `glm-4.5-flash` / `glm-4-flash-250414` under overload. Goals are generalized to **handoff / balance / data / plan / bill**, with support for **ordered goal chains** (continue to the next goal once a query result arrives; the human handoff always goes last). **The Android V0 call copilot is implemented** (separate repo [AutoIVRTel-Android](https://github.com/ningbojian/AutoIVRTel-Android): dialing / speakerphone / system ASR / prompts / notifications, with built-in mock calls and voice simulation); see [docs/android-executor.md](docs/android-executor.md). The V1 voice plan is settled as **on-device sherpa-onnx ASR + system TTS**. The Android mock-call menu scripts now have offline mirror cases on the Python side (carrier balance→handoff, balance→data, bank bill→handoff, identity check handing off immediately), so these flows regress without installing the app. Acceptance notes, open questions and known limits are in [REVIEW.md](REVIEW.md).

## Why

- Calling customer service means pressing keys through menus, listening to hold music and watching for a human — patience runs out fast.
- Most AI calling products are “conversation agents” that chat with the other side for you; this project is an “attention agent”: whatever can be self-served comes back as a result, and whatever needs a human puts you in front of one.
- It runs on your own phone and number: the merchant sees your number, so it can actually book/reserve, not just look up information.

## Scope

MVP does: query goals (balance/data/plan/bill) + human handoff + ordered goal chains + notification/handoff.

Does not do: payments, orders, entering passwords/OTPs/ID numbers/bank card numbers, impersonating the user, bulk dialing.
User-initiated only; hand off immediately at identity verification; recordings are locally encrypted by default and both parties are informed (executor implementation).

## Architecture

```
┌────────────── Android executor (V0 call copilot) ─────┐
│ Dial/speaker · system ASR · prompts/notifications     │
│ (automatic DTMF in V1)                                │
└───────────────────────┬───────────────────────────────┘
                        │ HTTP JSON (events/actions/progress)
┌───────────────────────▼─────────────────────────────┐
│ Python decision side                                  │
│  event → policy (rules/LLM) → action → logs/metrics  │
│  simulator (offline eval) · evaluator · bridge        │
└───────────────────────────────────────────────────────┘
```

- The phone handles audio and execution; Python only decides, which keeps offline testing easy and lets models be swapped.
- Events: `call_connected` / `ringback` / `prompt` / `hold_music` / `queue` / `human` / `user_takeover` / `call_ended`.
- Actions: `wait` / `dtmf` / `speak` / `request_human` / `handoff` / `report` / `end_call`.
- Goals: `handoff` (transfer to a human) or `query` (balance/data/plan/bill, etc.); a query goal returns `report` once the IVR answer arrives. Multiple goals run in order, the handoff goal must be last, and if a query cannot be followed by a human handoff the partial result is reported as-is.

## Quick start

Requires Python ≥ 3.10, zero runtime dependencies.

```bash
python -m agent                          # default goal: handoff
python -m agent --goal 查话费            # query goal
python -m agent --goal 查流量
python -m agent --goal 查套餐
python -m agent --goal 查话费 --goal 转人工          # goal chain
python -m agent --goal "查话费 → 查流量 → 转人工"    # arrow syntax also works
python -m agent --tree agent/trees/bank.json --goal 查账单
python -m agent --tree agent/trees/voice_carrier.json --goal 查流量
python -m agent --json                   # JSON decision log + summary
python -m unittest discover -s tests -v  # all offline tests (incl. mock-call mirrors)
```

Evaluate all scenarios (by goal chain):

```bash
python -m agent.evaluate --goal 查话费 --goal 转人工
python -m agent.evaluate --goal 查话费 --goal 转人工 --out reports/evaluation-chain.md
python -m agent.evaluate --goal 查话费
```

Sample output:

```
| IVR tree | Goal | Outcome | Goal reached | Steps | Sim time (s) | Key actions |
|---|---|---|---|---|---|---|
| bank | 查话费 | goal_reached | yes | 4 | 16.9 | goal reached: 查话费 |
| carrier | 查话费 | goal_reached | yes | 3 | 14.0 | goal reached: 查话费 |
| hold_long | 查话费 | human | no | 8 | 20.7 | human picked up |
...
Goal reached 3/6 (human answered 2/6), avg steps 4.0, avg sim time 12.3s
```

Goal-chain evaluation adds a “goal status” column:

```
| carrier | 查话费 → 转人工 | 查话费=reached; 转人工=reached | goal_reached | yes | 10 | 34.2 | ... |
| hold_long | 查话费 → 转人工 | 查话费=unresolved; 转人工=reached | partial | no | 8 | 20.7 | ... |
Goal reached 3/6 (human answered 5/6), avg steps 7.0, avg sim time 20.2s
```

`--goal-kind` forces the goal kind: `auto` (default, inferred from the goal text) / `handoff` / `query`. For example “办理套餐” is inferred as needing a human, while “查套餐” is a self-service query. Forcing a kind only applies to a single goal; in a chain each goal is inferred automatically.

### LLM policy (defaults to a free Zhipu model, off by default)

Zhipu GLM-4.7-Flash is the current free text model (200K context) with an OpenAI-compatible API:

```bash
# Git Bash: copy the template and fill in your key (.env is gitignored)
cp .env.example .env
# or set environment variables directly
export LLM_API_KEY=your-zhipu-key
export LLM_BASE_URL=https://open.bigmodel.cn/api/paas/v4
export LLM_MODEL=glm-4.7-flash

python -m agent --policy llm
python -m agent.evaluate --policy llm
```

On PowerShell use `$env:LLM_API_KEY="..."`. You can also put the config in `.env` at the project root (see `.env.example`); it is loaded automatically and never overrides existing environment variables.

- Verified with a real key: when `glm-4.7-flash` is overloaded it returns 429 / code 1305, and the client retries `glm-4.5-flash` then `glm-4-flash-250414` via `LLM_FALLBACK_MODELS`, remembering the model that worked.
- Free reasoning models emit thinking tokens first; a small `max_tokens` truncates the JSON. Default `LLM_MAX_TOKENS=1200`, and on truncation the request is retried once with double the budget.
- Requests carry `response_format={"type":"json_object"}`; if a compatible endpoint does not support it, the parameter is dropped and retried.
- To use another OpenAI-compatible service, just change `LLM_BASE_URL` / `LLM_MODEL`; `LLM_FALLBACK_MODELS` takes a comma-separated list of fallbacks.
- The LLM only handles menu events; hold/transfer/queue announcements (e.g. “正在为您转接，请稍候”), identity checks, human pickup, query results and hang-ups go through deterministic rules; the LLM may only choose keypress/speech/request-human/wait, never end the call or declare completion; failures fall back to the rule policy.
- Latency optimizations (also active with `--policy llm`): unambiguous menus take a rule fast path (pick the human entry directly, or the single option matching the goal keyword) without calling the LLM; LLM decisions for the same goal + menu + options are cached (max 256 entries, shared across sessions inside the bridge process); only ambiguous and voice menus hit the LLM.
- The LLM has a hard real-time budget: 2.5s per request and 3.0s total per decision (including fallback models), tunable via `LLM_TIMEOUT` / `LLM_TOTAL_TIMEOUT`; on timeout the request is aborted and the rule policy takes over, so the call never blocks. Every bridge response carries `elapsed_ms` and `decision_source` (`rule` / `cache` / `llm` / `fallback`, etc.) for client-side latency stats.
- The LLM prompt includes the goal kind: `query` prefers self-service entries, `handoff` prefers a human; without a clear query signal it falls back to rule-based menu order so the model does not guess unlabeled options.
- Every LLM decision receives the current active goal (in a chain, the goal being worked on), and the model picks its entry accordingly; when the model returns `speak` on a keypad menu, the option text is mapped to the matching key.
- Free models can still be rate-limited or retired; check the Zhipu console for the current quota.

Measured (2026-12-12; `glm-4.7-flash` fell back under overload, and consecutive calls also dropped to `glm-4-flash-250414`):

```
python -m agent --policy llm
[00] prompt: welcome to the mock carrier... press 0 for an agent -> dtmf 0
...
outcome=human reached_human=True steps=7 elapsed=19.9s

python -m agent --goal 查话费 --policy llm
[00] prompt: ... balance/data queries press 1 ... -> dtmf 1
[01] prompt: balance query press 1 ...           -> dtmf 1
[02] prompt: your balance is 58.30 yuan          -> report
Done 「查话费」: your balance is 58.30 yuan (step 3, ~14s)

python -m agent --goal 查话费 --goal 转人工 --policy llm
[02] balance 58.30 yuan -> report
[03] balance press 1, data press 2, plan press 3, agent press 0 -> dtmf 0
...
All goals done: 「查话费」58.30 yuan; human agent reached, please take over. (step 10, ~34s)
```

### What ASR and TTS are

- **ASR** (speech recognition): turns the speech on the call into text so the decision side can “read” the menu.
- **TTS** (speech synthesis): speaks short phrases like “转人工” for voice navigation.

They are different from LLMs. As chosen, V1 uses **on-device sherpa-onnx ASR + system TTS**: call audio never leaves the phone, there is no per-minute cloud cost, and it runs offline. The trade-offs are a larger APK (runtime + small Chinese model, bundled or downloaded on first launch), CPU/battery cost, and the need to resample 8kHz narrowband audio and measure accuracy. Zhipu GLM-ASR-2512 (~0.012 CNY/min) remains an optional high-accuracy cloud mode; GLM-TTS (2 CNY per 10k characters) is not required for V1. See [docs/android-executor.md](docs/android-executor.md).

Note: sherpa-onnx is not a separate app you install; it is a “runtime library + model files” bundled into our APK or downloaded on first launch. Users only install our app. See “端侧 ASR 的打包形态” in the executor doc for details.

### Executor bridge

```bash
python -m agent.bridge --port 8765

# Goal chain: check balance, then hand off to a human
curl -s -X POST http://127.0.0.1:8765/calls \
  -H 'Content-Type: application/json' \
  -d '{"goals":["查话费","转人工"]}'

curl -s -X POST http://127.0.0.1:8765/calls/<call_id>/events \
  -H 'Content-Type: application/json' \
  -d '{"type":"prompt","text":"话费流量查询请按1，转人工请按0","meta":{"options":[{"digit":"1","label":"话费查询"},{"digit":"0","label":"转人工"}]}}'
```

Full protocol in [docs/bridge-protocol.md](docs/bridge-protocol.md).

### Voice task intake (speak first, then dial)

`POST /intake` turns natural language into ordered goals: clear intent goes straight to ready; missing slots produce numbered follow-up questions/options for explicit selection; high-risk operations require confirmation.

```bash
curl -s -X POST http://127.0.0.1:8765/intake \
  -H 'Content-Type: application/json' \
  -d '{"text":"帮我查流量"}'
# {"intake_id":"...","reply":"Which month's data? 1 this month, 2 last month.","options":[...],
#  "intents":["查流量"],"goals":[],"missing_slots":["month"],"ready":false,...}

curl -s -X POST http://127.0.0.1:8765/intake \
  -H 'Content-Type: application/json' \
  -d '{"intake_id":"...","text":"当月"}'
# {"ready":true,"goals":["查流量"],"summary":"查流量",...}
```

- Supported: `查话费` / `查套餐` (ready immediately), `查流量` / `查账单` (asks for month), `转人工`, chained phrasing (e.g. `查话费然后转人工`), and high-risk operations such as `取消套餐` (asks for the target service + explicit confirmation, then only hands off to a human).
- Once `ready=true`, pass `goals` to `POST /calls` to start the call. Passing goals directly to `POST /calls` still works.
- The Android app main screen uses this endpoint: TTS playback of replies, microphone voice input, numbered option buttons, and the recognized goal is filled into the call goal automatically.

Every pushed event returns `progress`, ready to show to the user:

```json
{
  "action": {"type": "dtmf", "value": "1", "reason": "query option: 话费查询"},
  "done": false,
  "progress": {
    "step": 1,
    "outcome": "incomplete",
    "summary": "Pressing key 1 (step 1)",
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

When a result is found, the executor pushes `meta.goal_reached=true` and `meta.answer`, and the decision side returns `report`. A single goal ends with `done=true`; a goal chain keeps `done=false`, moves `progress.active_goal` to the next item and marks the first entry in `progress.goals` as `reached` until the last goal finishes. The summary carries `result` and “已完成「查话费」：……”; a handoff goal still returns `handoff` with “已到达真人客服，请接管……” in the summary. The executor uses `summary` for notifications and the takeover/result screen, so it is no longer a black box.

## Identity verification and safety

- `meta.verification=true`, or a prompt containing "请输入 / 请提供" together with "身份证 / 密码 / 验证码 / 卡号 / CVV / 安全码" → immediate `handoff`.
- Never stored or entered: passwords, OTPs, ID numbers, bank card numbers.
- Repeated identical menus → `request_human`; human pickup → `handoff` + user notification.
- User-initiated only; no bulk dialing; PIPL and telecom regulations reviewed before launch.

## Layout

```
agent/
  types.py       events/actions/goals
  policy.py      rule policy + LLM policy (with fallback)
  intake.py      natural-language intent dialog / slot filling / high-risk confirmation
  llm.py         OpenAI-compatible client and JSON action parsing
  simulator.py   JSON IVR tree simulator (menu/verification/result/hold/queue/human)
  session.py     event → policy → action, logs / outcome / progress summary
  bridge.py      executor HTTP bridge
  evaluate.py    all-scenario evaluation
  trees/         6 sample IVR trees (fictional menus, carrier by default)
tests/           offline tests (incl. mirrors of the Android mock-call scripts)
docs/            executor design and bridge protocol
REVIEW.md        acceptance notes: decisions, questions, limits
```

## Outcomes

| Outcome | Meaning |
|---|---|
| `goal_reached` | All goals done (query got a result; the last goal of a chain also completed) |
| `human` | Human reached and handed off; a single query goal is marked `goal_reached=false` |
| `partial` | Chain partly done, e.g. balance checked but no human reached; per-goal state is in `goals` |
| `verification_handoff` | Identity verification encountered, safe handoff |
| `ended` | Call ended |
| `max_steps` | Step limit exceeded (loop protection) |
| `incomplete` | Any other unfinished case |

The CLI exit code follows `goal_reached`: 0 when all goals complete, otherwise 1.

## Platforms and iOS

- **Android (first)**: runs on your own phone and number; the app handles dialing, speakerphone, ASR/TTS, DTMF and takeover notifications. Free, but limited by device/ROM call-audio restrictions.
- **iOS (deferred, cloud mode)**: iOS does not let third-party apps read cellular call audio, send in-call DTMF, or auto-tap across apps, so the free “navigate on the phone” mode is not feasible. The workable path is cloud bridging: the app places a VoIP call (WebRTC/SIP) to a gateway, the gateway dials the merchant, the AI navigates in the cloud, and the user is bridged in when a human answers. The cost is cloud lines, per-minute billing and telecom compliance; the merchant sees a service number, not the user's number. **Not in this stage; scheduled after Android V1.**
- Conclusion: Android first with the free on-device mode; iOS covered by a paid cloud mode, which does not affect distribution, only the cost structure.

## Roadmap

- [x] Decision core + rule policy + simulator + tests
- [x] Generalized goals: handoff / balance / data / plan / bill, `report` carries the result
- [x] Ordered goal chains: balance → handoff / balance → data, partial success reported honestly
- [x] LLM policy (structured output + fallback, default Zhipu GLM-4.7-Flash; verified with a real key)
- [x] Hold/queue/verification/human events and metrics
- [x] Executor HTTP bridge + protocol
- [x] Progress summary (bridge/CLI)
- [x] Carrier launch scenario tree
- [x] Android V0 call copilot (dial/speaker/system ASR/prompts/notifications, separate repo; incl. mock calls and voice simulation)
- [ ] Android V1 executor (on-device ASR/TTS, automatic DTMF, takeover notifications)
- [ ] On-device ASR (sherpa-onnx streaming Chinese model + 8kHz resampling/accuracy evaluation)
- [ ] Real hotline recordings and evaluation set
- [ ] Audio-level hold-music / human detection
- [ ] Takeover UI (summary card / full-screen notification)
- [ ] iOS cloud mode (WebRTC/SIP + compliance, deferred)
- [ ] Optional cloud mode (SIP/CPaaS)

## Relationship to FlashPhone

The executor references the [FlashPhone](https://github.com/DzsGatsby/FlashPhone) (Apache-2.0) fork: <https://github.com/ningbojian/FlashPhone>. We settled on a **thin shell + separate repo** approach: the Android executor lives at <https://github.com/ningbojian/AutoIVRTel-Android>, where V0 already implements dialing/speakerphone/system ASR/prompts/notifications and later reuses its call/audio/DTMF/notification capabilities; this repo focuses on IVR navigation policy, evaluation and the handoff loop. Reused code keeps the Apache-2.0 attribution and NOTICE; general upstream improvements go back as small PRs.

## Docs

- [docs/bridge-protocol.md](docs/bridge-protocol.md) — HTTP protocol between executor and decision side
- [docs/android-executor.md](docs/android-executor.md) — Android executor design (incl. ASR/TTS, iOS cloud mode)
- [reports/evaluation-chain.md](reports/evaluation-chain.md) — “查话费 → 转人工” goal-chain evaluation
- [REVIEW.md](REVIEW.md) — 2026-12-12 acceptance notes and open items

## References

- Zhipu model overview (free model list): <https://docs.bigmodel.cn/cn/guide/start/model-overview>
- Zhipu API pricing (ASR/TTS): <https://docs.bigmodel.cn/cn/guide/start/pricing>
- Zhipu OpenAI-compatible API: <https://docs.bigmodel.cn/cn/guide/develop/openai/introduction>

## License

Apache-2.0