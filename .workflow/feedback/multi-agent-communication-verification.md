---
name: multi-agent-communication-verification
description: 两轮实验验证 Agent 间通信方案——名字 vs agentId
metadata:
  type: feedback
---

# 多 Agent 通信验证

**日期**: 2026-08-05
**相关**: [[multi-agent-test-coordination]]

## 背景

内网 FST 测试需要同时启动多个服务，人工测试时通过多个终端判断状态并在正确时机交互。探讨是否能用多个子 Agent 各自管理一个进程、协调者统一管理的方式模仿人的操作。

## 实验设计

进行了两轮对比实验：

| | 第一轮 | 第二轮 |
|------|--------|--------|
| 寻址方式 | 名字 (e.g. "service-monitor-b") | agentId (e.g. "ac7e...") |
| 子 Agent 数 | 3 (B, C, D) | 2 (Y, Z) |
| 交互轮次 | 4 轮 | 5 步 |
| P2P 链路 | B↔C, C↔D, D↔B (3条) | Y↔Z (1对，双向) |

## 结论

两轮实验均验证了以下能力：
- ✅ 主会话 spawn 协调者 Agent
- ✅ 协调者 spawn 多个子 Agent
- ✅ 协调者 → 子 Agent 指令下发与状态收集
- ✅ 子 Agent ↔ 子 Agent 对等直接通信
- ✅ 多轮交互中状态正确演变

### 名字 vs agentId 对比

| 维度 | 名字 | agentId |
|------|------|---------|
| 可读性 | ✅ 高 | ❌ 随机 hash |
| 消息是否泄露到 main | ❌ 子 Agent "顺手" 发 main | ✅ 无泄露 |
| 协调者等待阻塞 | ❌ 消息投错对象导致反复等待 | ✅ 无明显阻塞 |
| 最小权限 | ❌ 子 Agent 知道 main 名字，容易"好心"抄送 | ✅ 子 Agent 只知道一个 hash，无法猜出其他地址 |

**Why:** 用名字时子 Agent 知道自己是 "service-monitor-b"，也知道 main 叫 "main"，会习惯性地把状态报告同时发给 main。多条消息分散投递导致协调者反复等待。用 agentId 时子 Agent 只拿到一个随机字符串，不知道 main 叫什么，通信路径被强制收敛到一条。

**How to apply:** 多 Agent 协调测试方案中，子 Agent 之间以及子 Agent 向协调者通信应使用 agentId。主会话可以在 spawn 后告知每个 Agent 其自身的 agentId 以及协调者的 agentId。对等通信时由协调者告知对方的 agentId。只有最终汇总报告需要发给 main。
