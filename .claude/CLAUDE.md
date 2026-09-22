# FST 测试工作流（test-workflow）

## 目标

由内网 Claude Code 启动模块所需的最小业务系统，控制多个服务与交互式测试程序，结合程序日志验证业务场景，并生成可回溯的统一报告。

## 命令

```text
/test-workflow-init <module> [特殊测试备注]
/test-workflow <module> [测试范围或业务需求]
/test-workflow --resume <TEST_WORKFLOW_ID>
/test-workflow --cleanup <TEST_WORKFLOW_ID>
```

模块首次使用前运行init。AI调研和人工确认完成后，init会用选项框询问是否立即开始接入验收。

## 模块接入契约

每个模块提供：

```text
.workflow/modules/<module>/module.json
.workflow/modules/<module>/TESTING.md
```

- `module.json` 保存已确认的路径、命令、程序、日志、输入模式和超时；
- `TESTING.md` 保存业务链路、程序角色、交互步骤、语义检查点和特殊备注；
- 不确定的信息保留 `TODO(模块负责人确认)`，不要猜测；
- `DRAFT` 表示关键接入信息尚未人工确认，禁止测试；
- `UNVERIFIED` 表示关键事实已确认，只允许acceptance接入验收；
- `READY` 表示接入验收总体PASS，允许正式测试；非阻塞TODO可以保留。

init 可以检查现场进程，但不得记录“某时刻发现服务正在运行”，也不得假设正式测试时仍会运行。名字服务进程为 `s_xds`。

## TEST_WORKFLOW_ID 与运行产物

ID 包含模块前缀：

```text
signals_20260717_124300
signals_20260717_124300_01  # 同秒冲突
```

所有本次临时资源统一放入：

```text
.workflow/state/<TEST_WORKFLOW_ID>/
```

其中包括 `state.json`、`events.jsonl`、FIFO、控制台补充输出及进程信息。最终报告为：

```text
.workflow/reports/<TEST_WORKFLOW_ID>.md
```

状态、事件、Agent任务、脚本参数和报告必须使用同一个完整 ID。

## 强制生命周期

每次运行必须完整读取并遵守 `.workflow/config/lifecycle.md`。业务步骤可以由 Claude 根据现场动态判断，但以下基础协议不能省略：

```text
new → DISCOVERING → PLANNING → STARTING
→ 业务观察/交互/验证 → set-result
→ CLEANING_UP → complete-cleanup
→ REPORTING → validate-report → finish
```

每次阶段变化都调用 `state.py transition`；每个程序、Agent和临时资源都要登记。`finish` 只能在清理完成、报告与state一致且报告校验通过后执行。

## 主控与程序子 Agent

执行 `/test-workflow` 时，main创建独立的 `test-workflow-orchestrator` 主控Agent。main只转交用户决定和展示关键进度；独立主控直接创建程序控制子Agent，避免开发工作流和测试日志共同占用main上下文。

- 每个程序默认由一个子Agent独占；只有模块控制卡明确允许时，无交互的被动基础服务才能合并；
- 子 Agent理解本程序代码、控制输入、增量读取日志并判断局部状态；
- 子 Agent之间不通信，只向主控报告；
- 主控使用工具返回的 `agent_id` 恢复和通信，不依赖显示名称；
- 一个Agent管理多个简单程序时，序号和日志游标按 `(agent_id, program_id)` 分别保存；
- 独立主控是 `state.json`、`events.jsonl` 和报告的唯一写入者；
- 子 Agent只返回摘要、日志路径、偏移和关键证据，不回传大段日志。

程序子Agent负责所属程序的启动/复用、FIFO/PTY/tmux、日志、语义等待和停止。主控只登记state、分派动作和协调时序，正常流程不得越权直接操作程序。

子Agent长等待时的状态消息不是硬心跳。沉默只触发无副作用查询；模型仍在running/busy时不替换、不重发动作、不误判业务超时。

事件到达顺序不等于发生顺序。主控必须结合场景步骤、动作 ID、`observed_at`、`source_seq`、程序标识和日志偏移还原时序。

跨程序动作必须使用同一ACTION_ID同时布置发起动作和上下游观察检查点。发生问题时联合相关日志窗口和RPC代码，找出最后成功与首个缺失检查点；根因结论使用 `CONFIRMED / LIKELY / UNDETERMINED`。

所有通过 `process_io.py send` 发送的FIFO输入都要先登记按程序保存的 `pending_actions`，确认日志结果后再按程序标记完成。同一程序一次一个未完成动作，不同程序可交错操作。PTY/tmux等其他输入至少对不可安全重复的动作采用同一规则。部分写入或恢复遇到pending时先根据日志判断是否已执行，禁止整条盲目重发。

## 交互与日志

- 默认通过本次 state 目录中的命名 FIFO 向程序 stdin 输入；
- init只从代码分析FIFO/TTY可行性；人工确认后的acceptance才真实验证输入方式，程序依赖终端行为时改用PTY/tmux；
- 服务日志常见于 `product/log`，测试程序日志常见于 `product/bin/log`，但每个模块必须确认实际路径；
- 日志是结果和状态的主要输出，按本次起始偏移/时间窗口增量分析，并处理轮转或截断；
- 使用“观察—判断—操作”循环，固定观察间隔不能代替语义就绪判断。

## 代码分析与测试资产

模块可通过可选 `test_assets` 引用项目 `.claude/skills` 或负责人提供的已有测试资产，具体规则见 `.workflow/modules/README.md`。init只读调研并随模块事实确认，运行时按用途和程序归属加载；复杂步骤留在原skill和TESTING.md，不要求改造成统一框架。Skill不能绕过程序控制、动作登记、清理或业务代码修改边界，报告记录实际复用来源。

运行前分析用户需求、当前代码改动、相关 RPC/协议和已有测试，确定受影响的业务场景。现有测试程序或测试用例不适合时，主控一次性说明原因、文件、范围和重测方式，获得用户确认后才能调整。

测试工作流不得修改业务模块代码。有效执行后出现的业务失败直接记为 `FAIL` 并写入报告，不在测试流程中修复业务缺陷。

## 进程与安全

1. 每次正式运行都重新检查现场进程、二进制、配置和日志。
2. 已有且可信的程序可标记为 `reused`；交互式程序只有仍存在可控制输入通道时才能复用，否则本次重新启动。需要停止或重启既有程序时先确认。
3. 新启动程序标记为 `started_by_workflow`，记录 PID、命令和 Linux 启动标识。
4. 先创建子Agent并只读初始化；启动或复用后立即 `register-program`，再按程序 `register-agent` 并登记资源。恢复用 `recover-launch` 补齐已有回执，不新启动程序。
5. 清理前重新验证 PID 身份，只停止 `started_by_workflow`，并逐项登记清理结果。
6. 禁止按模糊进程名批量 `pkill` 或 `killall`，禁止停止 `reused` 程序。
7. 正常、失败、超时和中断恢复路径都必须进入统一清理与报告协议。

## 重试边界

默认上限由 `.workflow/config/workflow.json` 管理：

- 服务启动最多 2 次；
- 环境性失败自动重试 1 次；
- 测试资产调整最多 2 轮，每轮都需要确认；
- 业务失败不自动重跑；
- 每次操作前用 `state.py increment` 计数；返回 `allowed:false` 后不得执行该操作；
- 达到上限后设置现有结果，进入清理并报告证据。

模块可以覆盖时间限制，但不能取消总运行时限和进程安全规则。超时由观察循环检查，恢复不重新计时；没有独立watchdog，不保证模型或工具阻塞期间实时停止。

## 报告

独立主控Agent负责撰写报告，测试程序只需提供自身日志、输出和业务结果。报告头遵守 `.workflow/config/report-template.md`，最终使用 `state.py validate-report` 同时校验报告语义和state一致性。

总体状态为 `PASS / FAIL / BLOCKED / ERROR / TIMEOUT`，业务状态独立为 `PASS / FAIL / NOT_RUN / UNKNOWN`。清理失败时总体状态必须是 `ERROR`，但保留实际业务状态。报告正文记录业务场景、程序时序、交互摘要、Agent ID、原始日志路径、关键证据和清理结果，不复制无关长日志或敏感输入。
