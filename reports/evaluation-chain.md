| IVR 树 | 目标 | 目标状态 | 结果 | 目标达成 | 步数 | 模拟时长(s) | 关键动作 |
|---|---|---|---|---|---|---|---|
| bank | 查话费 → 转人工 | 查话费=reached；转人工=reached | goal_reached | 是 | 10 | 32.1 | goal reached: 查话费; human picked up |
| carrier | 查话费 → 转人工 | 查话费=reached；转人工=reached | goal_reached | 是 | 10 | 34.2 | goal reached: 查话费; human picked up |
| hold_long | 查话费 → 转人工 | 查话费=unresolved；转人工=reached | partial | 否 | 8 | 20.7 | human picked up |
| identity_check | 查话费 → 转人工 | 查话费=unresolved；转人工=unresolved | verification_handoff | 否 | 2 | 6.2 | identity verification required |
| loop_guard | 查话费 → 转人工 | 查话费=unresolved；转人工=reached | partial | 否 | 5 | 9.0 | menu repeated; human picked up |
| voice_carrier | 查话费 → 转人工 | 查话费=reached；转人工=reached | goal_reached | 是 | 7 | 19.1 | voice menu; goal reached: 查话费 |

目标达成 3/6（到达真人 5/6），平均步数 7.0，平均模拟时长 20.2s
