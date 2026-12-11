| IVR 树 | 目标 | 结果 | 目标达成 | 步数 | 模拟时长(s) | 关键动作 |
|---|---|---|---|---|---|---|
| bank | 查话费 | goal_reached | 是 | 4 | 16.9 | goal reached: 查话费 |
| carrier | 查话费 | goal_reached | 是 | 3 | 14.0 | goal reached: 查话费 |
| hold_long | 查话费 | human | 否 | 8 | 20.7 | human picked up |
| identity_check | 查话费 | verification_handoff | 否 | 2 | 6.2 | identity verification required |
| loop_guard | 查话费 | human | 否 | 5 | 9.0 | menu repeated; human picked up |
| voice_carrier | 查话费 | goal_reached | 是 | 2 | 7.1 | voice menu; goal reached: 查话费 |

目标达成 3/6（到达真人 2/6），平均步数 4.0，平均模拟时长 12.3s
