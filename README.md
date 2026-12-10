# AutoIVRTel

> 全自动 IVR 电话代办 Agent：替你拨号、听菜单、按键/说话、排队等待，真人接起后把你接进通话。

## 为什么做这个

打客服电话的痛点不是"找不到号码"，而是：菜单层级深、反复按键、长时间排队，用户的耐心在电话前被耗尽。

AutoIVRTel 的目标是把你从"听 8 个选项按 0"里解放出来：

- **它替你打**：自动拨号、实时听 IVR 播报、自主决策按键或说话。
- **它替你等**：识别等待音乐和排队播报，等到真人接起。
- **它叫你接**：检测到真人后通知你，你直接开口接管——电话始终在你自己的手机上。

定位是**注意力代理**，不是"AI 替你聊完"：导航到人工就停，业务沟通交还给你。

## 目标与边界

- MVP 目标：**到达真人并交接**。不代办业务、不查信息、不输入任何账号密码。
- 非目标：批量外呼、营销呼叫、身份核验代办、冒充本人。
- 技术路线：Android 执行端（用户自己的 SIM 卡）+ Python 决策端（状态机 / Policy / LLM），决策逻辑与传输层解耦。

## 架构

```
┌─────────────────────────┐         ┌──────────────────────────┐
│ Android 执行端（Kotlin） │         │ Python 决策端（本仓库）    │
│ SIM 拨号 / 双向音频      │ ⇄ WS ⇄ │ 状态机 / Policy / LLM     │
│ DTMF 按键 / 通知接管     │         │ 决策日志 / 指标            │
└─────────────────────────┘         └──────────────────────────┘
                                                 │
                                      ┌──────────────────┐
                                      │ IVR 模拟器（离线） │
                                      └──────────────────┘
```

- **事件**：菜单播报、等待音乐、排队播报、真人接起、用户接管、挂断。
- **动作**：`WAIT` / `DTMF` / `SPEAK` / `REQUEST_HUMAN` / `HANDOFF` / `END_CALL`。
- 今天跑在模拟器上，明天接 Android 执行端，以后可加 SIP 云端传输——决策核心不变。

## 快速开始

只依赖 Python 3.10+，无第三方库：

```bash
# 用示例银行 IVR 树跑一次完整决策
python -m agent

# 语音导航 IVR（SPEAK 模式）
python -m agent --tree agent/trees/voice_carrier.json

# 输出 JSON 决策日志
python -m agent --json

# 跑测试
python -m unittest discover -s tests -v
```

预期输出（节选）：

```
[00] prompt: 欢迎致电示例银行...        -> dtmf 1  # fallback option: 个人业务
[01] prompt: 个人业务请选择...          -> dtmf 1  # fallback option: 信用卡
[02] prompt: 信用卡业务...              -> dtmf 0  # human option: 转人工
[03] hold_music: hold music            -> wait    # hold_music
[05] queue: 您前面还有2位客户，请稍候    -> wait    # queue
[06] human: 您好，客服专员为您服务       -> handoff # human picked up

reached_human=True steps=7
```

## 目录结构

```
agent/
  types.py       事件 / 动作 / 目标定义
  policy.py      Policy 接口 + 规则策略（占位，后续替换为 LLM 策略）
  session.py     会话循环：事件 → 决策 → 动作
  simulator.py   本地 IVR 模拟器（菜单 / 等待音乐 / 排队 / 真人）
  trees/         示例 IVR 树（JSON）
  __main__.py    CLI 入口
tests/
  test_session.py
```

## Roadmap

- [x] 决策核心 + IVR 模拟器 + 规则策略
- [ ] LLM 策略（结构化输出 + Function Call）
- [ ] 等待 / 排队 / 真人检测策略与计时
- [ ] Android 执行端（基于 FlashPhone fork 参考，Apache-2.0）
- [ ] 真线冒烟测试与指标：到人工成功率、平均时长、接管成功率、单次成本

## 与 FlashPhone 的关系

- Android 执行端参考 / 复用 [DzsGatsby/FlashPhone](https://github.com/DzsGatsby/FlashPhone)（Apache-2.0）的通话音频、DTMF、接管与通知能力；本项目的 fork 在 [ningbojian/FlashPhone](https://github.com/ningbojian/FlashPhone)。
- 本仓库的核心是**IVR 导航 → 等待 → 真人交接**的决策层与评估体系，与上游项目解耦。

## 安全与合规

- 仅限用户本人发起、本人号码、本人设备；不提供批量外呼能力。
- 不输入密码、验证码、身份证号；遇到身份核验立即交接给用户。
- 录音 / 转写在本机加密保存；对外提供服务需遵守《个人信息保护法》及电信相关规定。

## License

Apache-2.0
