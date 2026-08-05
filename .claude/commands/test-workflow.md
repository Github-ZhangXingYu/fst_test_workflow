---
name: test-workflow
description: 编排模块最小业务系统、交互式测试程序和日志分析，生成统一测试工作流报告
argument: 模块名与可选测试需求；也支持 --resume 或 --cleanup TEST_WORKFLOW_ID
---

# /test-workflow

```text
/test-workflow <module> [测试范围或业务需求]
/test-workflow --resume <TEST_WORKFLOW_ID>
/test-workflow --cleanup <TEST_WORKFLOW_ID>
```

执行本命令的主 Claude Code 会话就是 orchestrator。不要再创建编排器子 Agent；程序控制子 Agent必须由主会话直接创建、登记和恢复。

开始前完整读取并遵守：

- `.workflow/config/workflow.json`
- `.workflow/config/lifecycle.md`
- `.workflow/config/report-template.md`
- `.workflow/modules/<module>/module.json`
- `.workflow/modules/<module>/TESTING.md`

`lifecycle.md` 是强制协议，不是参考建议。业务场景可以动态判断，但不得跳过其中任何登记、transition、计数、清理、校验和finish条件。

## 新运行

1. 把用户范围归一化为 `default`、`acceptance`、`scenario:<id>` 或 `custom:<name>`。
2. 使用 `state.py new` 创建包含模块前缀的 `TEST_WORKFLOW_ID`。
3. transition到 `DISCOVERING`，分析用户需求、当前代码改动、RPC/协议和已有测试。
4. transition到 `PLANNING`，现场核对二进制、配置、进程、日志及风险，形成简短计划。
5. transition到 `STARTING`，按生命周期协议启动/复用并登记每个程序、Agent和临时资源。
6. 在 `WAITING_READY / INTERACTING / VERIFYING / ANALYZING` 中执行“观察—判断—操作”，每次phase变化都调用transition。
7. 得出结果后调用 `set-result`，无论PASS、业务失败、阻塞、错误或超时，都进入统一清理、报告和finish路径。

正常无副作用计划直接执行。只有停止/重启既有进程、未授权外部副作用和调整测试资产时才询问用户。

## 程序控制子 Agent

使用 `test-workflow-program-controller`：

- 复杂交互程序通常一程序一Agent；简单基础服务允许共享一个Agent；
- 使用工具返回的真实 `agent_id`，不依赖显示名称；
- 共享Agent时必须为每个程序分别 `register-agent`，序号和日志游标按 `(agent_id, program_id)` 隔离；
- 子 Agent之间不通信，只向主控返回结构化事件；
- 子 Agent按阶段唤醒，从登记的inode/偏移继续读取，不持续占用上下文监听；
- 长日志与代码分析留在子 Agent上下文中，主控只接收摘要和证据位置；
- 内网版本无法按ID恢复时，创建新Agent并传入同一程序游标，在报告中记录兼容降级。

主控是 `state.json` 与 `events.jsonl` 的唯一写入者。

## 交互规则

- 默认通过本次state目录的FIFO输入，FIFO不兼容时使用模块确认过的PTY/tmux；
- 已有交互式程序没有可控制输入通道时不得静默复用；
- 固定间隔只表示再次观察的频率，不能代替业务就绪判断；
- 所有通过 `process_io.py send` 发送的FIFO输入都必须先登记绑定目标程序的 `pending_action`，日志确认完成后调用 `complete-action`；
- 收到多个程序事件时按业务步骤、动作ID、时间、每程序序号和日志偏移重建时序，不按消息到达顺序判断。

## 结果与职责边界

总体 `STATUS`：`PASS / FAIL / BLOCKED / ERROR / TIMEOUT`。

独立 `BUSINESS_STATUS`：`PASS / FAIL / NOT_RUN / UNKNOWN`。例如业务测试通过但清理失败时：

```text
STATUS: ERROR
BUSINESS_STATUS: PASS
```

业务失败只记录并报告。工作流不得修改 `service/` 等业务模块代码，不在测试流程中修复业务缺陷。

测试程序或测试用例确需调整时，由主控一次性说明原因、文件、范围和重测方式；用户确认后才能修改，并在修改前执行测试资产调整计数。

## 恢复与清理

`--resume` 必须先调用 `state.py resume-plan`，逐一核对登记进程，按 `(agent_id, program_id)` 恢复Agent。如果存在未完成动作，先用日志确认其是否生效，禁止直接重发。

`--cleanup` 必须处理state中所有程序实例和临时资源：只停止身份匹配的 `started_by_workflow`，保留 `reused`，逐项记录结果，然后完成报告。不得使用模糊 `pkill/killall`。

达到任意次数限制且返回 `allowed:false` 时，禁止继续该操作，立即根据现有证据设置结果并进入清理。

最终报告写入 `.workflow/state/<TEST_WORKFLOW_ID>/report.md`。必须先通过 `state.py validate-report`，清理完成且报告未被修改时，`state.py finish` 才会允许进入 `COMPLETED`。
