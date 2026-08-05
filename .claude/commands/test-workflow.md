---
name: test-workflow
description: 编排模块最小业务系统、交互式测试程序和日志分析，生成统一测试工作流报告
argument: 模块名与可选测试需求；也支持 --resume 或 --cleanup TEST_WORKFLOW_ID
---

# /test-workflow

使用方式：

```text
/test-workflow <module> [测试范围或业务需求]
/test-workflow --resume <TEST_WORKFLOW_ID>
/test-workflow --cleanup <TEST_WORKFLOW_ID>
```

执行本命令的主 Claude Code 会话就是测试工作流主控（orchestrator）。不要再启动一个编排器子 Agent，因为程序控制子 Agent 必须由主会话直接创建、记录和恢复。

开始前完整读取：

- `.workflow/config/workflow.json`
- `.workflow/modules/<module>/module.json`
- `.workflow/modules/<module>/TESTING.md`
- `.workflow/config/report-template.md`

## 新建运行

1. 使用 `.workflow/scripts/state.py new` 创建全局唯一的 `TEST_WORKFLOW_ID`。ID 已包含模块前缀，例如 `signals_20260717_124300`。
2. 所有本次状态、事件、FIFO、控制台补充输出和 PID 信息都放在 `.workflow/state/<TEST_WORKFLOW_ID>/`。
3. 分析用户需求、当前代码改动、相关 RPC/协议及已有测试，确定受影响的业务场景。
4. 现场重新检查二进制、配置、进程和日志；不得依赖 init 时观察到的运行状态。
5. 形成简短计划并直接执行。只有停止或重启既有进程、产生未授权外部副作用、调整测试资产等操作才需要用户确认。

## 程序控制子 Agent

主控根据场景启动 `test-workflow-program-controller`：

- 每个需要持续理解、交互和判断的程序使用一个子 Agent；
- 简单基础服务允许由一个环境类子 Agent 合并负责；
- 记录工具实际返回的 `agent_id`，后续通信和恢复使用 ID，不依赖显示名称；
- 子 Agent之间不通信，只向主控返回结构化事件；
- 子 Agent按阶段唤醒，从上次日志偏移继续检查，不要求持续占用上下文监听；
- 如果内网版本不支持按 ID 恢复，重新创建子 Agent时必须传入原程序、日志偏移和最近状态，并在报告中记录兼容降级。

子 Agent的长日志与代码分析留在其上下文中，主控只接收摘要和证据位置。主控是 `state.json` 与 `events.jsonl` 的唯一写入者。

事件不能按消息到达顺序解释。主控必须使用场景步骤、动作 ID、`observed_at`、`source_seq`、程序标识和日志偏移重建时序，并使用 `state.py event` 持久化。

## 多程序交互循环

按照 `TESTING.md` 的业务检查点执行“观察—判断—操作”：

1. 启动或复用所需程序，记录 `started_by_workflow` 或 `reused`；既有交互式程序没有可控制输入通道时不得静默复用；
2. 唤醒相应子 Agent读取程序日志，判断启动进度和就绪状态；
3. 通过该程序在本次 state 目录中的 FIFO 输入交互命令；
4. FIFO 不兼容时，使用模块确认过的 PTY/tmux 方案；
5. 根据日志中的进度和语义检查点决定继续等待、执行下一动作或结束；
6. 固定间隔只代表再次观察的频率，不能用固定 sleep 直接宣布业务完成；
7. 每个阶段同时受模块超时、全局硬超时和次数限制约束。

## 结果与职责边界

- `PASS`：已执行场景全部符合预期；
- `FAIL`：系统和测试有效运行，但业务结果不符合预期；
- `BLOCKED`：依赖、配置、数据、账号或环境不足，无法有效测试；
- `ERROR`：测试资产、接入信息或工作流执行错误；
- `TIMEOUT`：在限制内无法确认启动、交互或业务结果。

业务失败直接记录并体现在报告中。测试工作流不得修改 `service/` 等业务模块代码，也不得把修复业务缺陷作为测试流程的一部分。

测试程序或测试用例属于测试资产。确因接口变化、覆盖不足或错误判定需要调整时，由主控一次性说明原因、文件、范围和重测方式；用户确认后才能修改，且优先在 init/接入验收阶段解决。

## 恢复、清理和报告

- `--resume`：读取指定 state，重新核对 PID 的命令行、启动标识和存活状态后继续；不能只信任旧 PID。
- `--cleanup`：只停止 state 中标记为 `started_by_workflow` 且身份仍匹配的进程，清理本次 FIFO；绝不停止 `reused` 进程。
- 正常结束和异常结束都要进入清理阶段，并尽力生成报告。
- 报告写入 `.workflow/feedback/<TEST_WORKFLOW_ID>.md`，由 Claude 编写并用 `validate_report.py` 校验。
- 接入验收完整通过时，将模块状态更新为 `READY`；`UNVERIFIED` 模块正式运行时只提示一次，不反复打断。

主控必须遵守 `.workflow/config/workflow.json` 中的重试上限。业务失败不得自动重跑；达到限制后停止循环、清理并报告现有证据。
