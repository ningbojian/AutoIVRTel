# 验收记录 — 2026-12-11

> 10 分钟版：先跑第五节命令，再逐条看第二、三节。带编号的条目可以直接回复编号，例如「Q1 用 DeepSeek，Q2 薄壳，Q4 银行」。

## 一、这次完成了什么

| 模块 | 状态 | 验证方式 |
|---|---|---|
| 决策核心（事件/动作/会话/结果分类） | 完成 | 单测 |
| 规则策略（人工优先/目标匹配/循环保护/语音菜单） | 完成 | 5 棵示例树 |
| LLM 策略（OpenAI 兼容 + JSON 校验 + 失败回退 + 重复保护） | 完成 | Fake client 单测；**未接真实 API** |
| 身份核验强制交接 | 完成 | `identity_check` 场景 |
| 等待/排队/真人事件与模拟时长 | 完成 | `hold_long` 场景 |
| 评估器（到达率/步数/时长/关键动作） | 完成 | `python -m agent.evaluate` |
| 执行端 HTTP bridge + 协议 | 完成 | BridgeSession 单测 |
| 示例 IVR 树 5 棵 | 完成 | 全部跑通 |
| 测试 | 19 个，全部离线通过 | `python -m unittest discover -s tests -v` |
| Android 执行端 | **未实现，只有方案** | `docs/android-executor.md` |

当前评估结果（规则策略）：

```
到达真人 4/5，平均步数 5.6，平均模拟时长 14.6s
```

`identity_check` 不是失败：它在要求输入身份证号前安全交接，结果分类为 `verification_handoff`。

## 二、我替你做的决定（可直接改）

- **D1｜零运行时依赖**：LLM 用标准库 `urllib` 调 OpenAI 兼容接口，不引入 `openai` SDK。改：换 SDK 只需替换 `agent/llm.py` 的 client。
- **D2｜LLM 只处理菜单事件**：等待、核验、真人、挂断走确定性规则。省钱、低延迟，且核验不经过模型。改：在 `LLMPolicy.decide` 里放开 `deterministic_action`。
- **D3｜默认规则策略**：`--policy llm` 才启用 LLM，避免没配 key 时不可运行。改：改 `__main__.py`/`bridge.py` 的默认值。
- **D4｜身份核验立即交接**：`meta.verification=true`，或播报同时含“请输入/请提供”和“身份证/密码/验证码/卡号/CVV/安全码”。绝不输入任何凭证。改：关键词在 `agent/policy.py` 顶部。
- **D5｜结果分类**：`human` / `verification_handoff` / `ended` / `max_steps` / `incomplete`。评估器按此统计。
- **D6｜模拟时长是估算**：播报按 `0.8 + 0.12×字数` 秒，等待音乐 3s/tick，排队 3s。不是实测。改：`agent/simulator.py` 常量。
- **D7｜HTTP 文本 bridge，不是 WebSocket**：手机端做 ASR/TTS，Python 只收发文本；简单、可 curl、零依赖。改：需要流式音频时再加 WebSocket 服务。
- **D8｜bridge 默认只绑 127.0.0.1、无鉴权**：本机开发用。上局域网/公网前必须加 token 和反向代理。
- **D9｜示例菜单全部虚构**：`bank`/`voice_carrier`/`loop_guard`/`identity_check`/`hold_long` 不对应真实热线，避免误导和隐私问题。
- **D10｜Android 只写方案不写代码**：当前环境没有 Android SDK/真机；硬写一个编译不过的 App 没有价值。方案、协议、里程碑已就绪。

## 三、需要你拍板

- **Q1｜LLM 供应商与模型？** 默认占位是 `gpt-4o-mini`；`.env.example` 示例填的是 DeepSeek。国内可达性/成本/效果需要你定。我推荐先用 DeepSeek 或通义，跑通再对比。
- **Q2｜Android 路线？** A) 直接在 FlashPhone fork 上改；B) 新建薄壳 App，只复用它的音频/DTMF/通知。我推荐 B：边界清楚，上游 PR 也容易。你 Kotlin 经验少，B 的代码量更小。
- **Q3｜仓库形态？** Android 代码放本仓库 monorepo，还是独立仓库？我推荐独立仓库，Gradle 与 Python 工具链分开。
- **Q4｜首发场景/线路？** 银行、运营商、政务、医院？示例树是虚构的，真实线路需要你提供或我们一起采集。我推荐先选 1 条你常打、菜单稳定的热线。
- **Q5｜产品名？** `AutoIVRTel` 是否最终名？商标/域名未查。名字可以最后定，不影响代码。
- **Q6｜ASR/TTS 用哪家？** 火山/阿里/讯飞/本地 Whisper？这决定 Android 端复杂度和单次成本。我推荐先云端 ASR（中文热线准确率优先），TTS 用系统自带。
- **Q7｜要不要“接管摘要”？** 真人接起时给用户看“现在到哪一步、对方最后说了什么”。我建议要，但会增加 UI 工作。
- **Q8｜确认放弃 iOS？** 通话音频和 DTMF 限制导致 iOS 不可行。我建议明确写进 README，避免用户误解。

## 四、已知问题/限制

- **I1** Android 执行端未编译、未真机验证；没有 Android SDK/设备。
- **I2** LLM 客户端未用真实 key 调用过；只验证了请求构造、JSON 解析、回退逻辑。
- **I3** 等待音乐/排队/真人是“事件级”模拟，不是音频分类；真实环境需要 VAD、音乐检测、说话人变化检测。
- **I4** 模拟时长不是实测；真实时长取决于线路和排队。
- **I5** 真实 IVR 菜单千变万化，规则策略只是 baseline；需要采集真实菜单做评测集。
- **I6** 语音菜单的 `speak` 在模拟器里用关键词匹配；真实环境依赖 ASR 质量。
- **I7** bridge 无鉴权、无 TLS、会话在内存；重启丢失，不适合公网多租户。
- **I8** 未处理打断（barge-in）、DTMF 发送时机、静音超时、动作执行失败重试。
- **I9** 未做并发/限流/持久化。
- **I10** 合规上线前需复核：仅用户主动发起、本人号码、不做批量外呼、不输入密码/验证码/身份证、录音双方告知、PIPL/电信条例。
- **I11** FlashPhone fork 目前只是 fork，未克隆、未改动；复用代码时补 Apache-2.0 NOTICE。
- **I12** GitHub 组织 `6mol-H2O` 的 OAuth App 限制仍在；当前用 PAT，约 30 天过期（约 2027-01-10），到期需重新登录。
- **I13** ego-browser 有新版本可用；按技能要求需要你批准后才升级，本次没动。

## 五、明天验收命令（约 10 分钟）

```bash
cd C:/Users/Lenovo/Desktop/job/repos/AutoIVRTel

# 1) 19 个离线测试
python -m unittest discover -s tests -v

# 2) 单场景：到达真人
python -m agent

# 3) 核验场景：应在输入身份证前交接
python -m agent --tree agent/trees/identity_check.json

# 4) 全场景评估
python -m agent.evaluate

# 5) bridge（另开一个终端）
python -m agent.bridge --port 8765
curl -s http://127.0.0.1:8765/health
curl -s -X POST http://127.0.0.1:8765/calls -H 'Content-Type: application/json' -d '{"goal":"转人工"}'
# 用返回的 call_id：
curl -s -X POST http://127.0.0.1:8765/calls/<call_id>/events \
  -H 'Content-Type: application/json' \
  -d '{"type":"prompt","text":"转人工请按0","meta":{"options":[{"digit":"0","label":"转人工"}]}}'
```

LLM 策略（需要 key，先设置环境变量，不要提交 `.env`）：

```bash
export LLM_API_KEY=...
export LLM_BASE_URL=https://api.deepseek.com/v1
export LLM_MODEL=deepseek-chat
python -m agent --policy llm
python -m agent.evaluate --policy llm
```

## 六、如果只做三件事（我的优先级）

1. **定 LLM + 语音供应商**，接真实链路，用 Copilot 模式（用户拨号、AI 只提示）跑一条真实热线。
2. **Android 薄壳**：拨号 + 免提 + ASR + 无障碍 DTMF + 真人接管通知。
3. **采集 20 条真实 IVR 菜单**，建成评测集，量化到达率、步数、真实等待时长。

## 七、本次明确没做

真机/真实热线、真实 LLM 调用、音频级状态检测、公网部署、iOS、App 备案/上架、商标查询。
