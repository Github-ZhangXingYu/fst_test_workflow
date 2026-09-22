# test-workflow 生命周期协议

本协议约束所有模块共同的运行登记、计数、恢复、清理和报告。独立主控Agent根据 `TESTING.md` 和现场日志判断业务步骤，但不得绕过本协议。

以下命令均从 FST 根目录执行，`<ID>` 表示完整 `TEST_WORKFLOW_ID`。

## 1. Phase 协议

正常主路径：

```text
CREATED
→ DISCOVERING
→ PLANNING
→ STARTING
→ WAITING_READY / INTERACTING / VERIFYING / ANALYZING
→ CLEANING_UP
→ REPORTING
→ COMPLETED
```

允许的业务循环由 `state.py` 校验，例如：

- `WAITING_READY → STARTING`：发现缺少依赖后补启动；
- `WAITING_READY ↔ INTERACTING`：启动阶段需要输入或继续等待；
- `INTERACTING ↔ VERIFYING`：执行动作并检查结果；
- `ANALYZING → STARTING/INTERACTING/VERIFYING`：允许的环境恢复或测试资产调整后重测。

`WAITING_USER` 是业务执行旁路，可从 `PLANNING`、`STARTING`、`WAITING_READY`、`INTERACTING`、`VERIFYING`、`ANALYZING` 进入。它会保存进入前的 phase，只允许返回原 phase 或进入 `CLEANING_UP`。任何正常、失败、阻塞、超时或用户中断路径最终都必须经过：

```text
set-result → CLEANING_UP → complete-cleanup → REPORTING
→ validate-report → finish
```

不得直接 transition 到 `COMPLETED`；只有 `finish` 能完成工作流。

## 2. 创建与现场分析

```text
python3 .workflow/scripts/state.py new \
  --module <module> \
  --scope <default|acceptance|scenario:id|custom:name>

python3 .workflow/scripts/state.py transition --id <ID> --phase DISCOVERING
python3 .workflow/scripts/state.py transition --id <ID> --phase PLANNING
python3 .workflow/scripts/state.py transition --id <ID> --phase STARTING
```

创建后立即保留命令输出的 ID。每次阶段变化都必须使用 `transition`，不能只在对话中声称已经进入某阶段。

## 3. 程序、Agent 与资源登记

每个程序默认由一个 `test-workflow-program-controller` 独占控制。主控在启动或复用程序前先创建子Agent，把主控的真实Agent ID、程序ID、工作流ID和控制卡传给它。由子Agent执行进程检查及 `process_io.py` 操作，主控只调用 `state.py` 登记其回执。

启动新程序的顺序必须是：

1. 主控创建程序子Agent，保留真实 `agent_id`，并立即向该ID补发 `CONTROLLER_AGENT_ID` 与 `ORCHESTRATOR_AGENT_ID`；
2. 主控先增加该程序启动计数；
3. 子Agent调用 `process_io.py launch` 并返回持久化launch receipt；
4. 主控立即 `register-program`，再用刚才的Agent ID执行 `register-agent`；
5. 主控登记FIFO等临时资源，日志路径保留在启动回执和程序登记中，无需作为清理资源重复登记。

复用程序时也先创建子Agent，由它用 `process_io.py inspect` 核对PID身份、日志和可控输入通道；然后由主控按 `register-program → register-agent` 登记。

启动新程序前必须先计数：

```text
python3 .workflow/scripts/state.py increment \
  --id <ID> --counter service_start.<program-id>
```

`allowed:false` 或退出码 `2` 表示达到上限：禁止执行本次启动，立即确定结果并进入清理。复用既有程序不增加启动次数。

启动工作流自有程序：

```text
python3 .workflow/scripts/process_io.py launch \
  --id <ID> --run-dir .workflow/state/<ID> --program <program-id> \
  --cwd <working-directory> -- <binary> <args...>
```

复用既有程序前可用 `process_io.py inspect --id <ID> --pid <pid>` 取得并核对 Linux 启动标识。`launch` 输出中的 PID、`start_ticks`、命令、FIFO和日志路径是后续登记依据。

每次启动或复用程序后必须登记一个实例：

```text
python3 .workflow/scripts/state.py register-program \
  --id <ID> --program <program-id> --instance-id <program-id#n> \
  --pid <pid> --start-ticks <linux-proc-start-ticks> \
  --ownership <started_by_workflow|reused> --command '<exact command>'
```

`process_io.py launch` 启动后、返回前在本次state目录写入 `launch.<program>.<pid>.json` 回执。主控立即登记程序及FIFO；登记前中断时，`resume-plan` 会在 `unregistered_launch_receipts` 中列出缺项。恢复时让控制器核对现场，主控调用：

```text
python3 .workflow/scripts/state.py recover-launch --id <ID> --receipt <launch-receipt-path>
```

此命令仅在 `STARTING / CLEANING_UP` 补登记程序及FIFO，不操作进程，重复调用不会重置清理结果。后续操作仍须核对PID身份。回执损坏时不猜测PID，`complete-cleanup` 将其记为清理失败，以总体 `ERROR` 生成报告；有效但未登记的回执必须先补录。

程序登记后，使用工具实际返回的 `agent_id` 登记。只有模块控制卡明确允许时，一个Agent才能管理多个无交互的简单基础服务；每个程序仍要单独登记：

```text
python3 .workflow/scripts/state.py register-agent \
  --id <ID> --agent-id <agent-id> --program <program-id> \
  --source-seq 0 --log-path <path> --log-inode <inode> --log-offset <offset>
```

状态按 `(agent_id, program_id)` 分别保存序号和日志游标。子 Agent内部也必须为每个程序维护独立 `source_seq`。

FIFO 等需要删除的资源必须登记：

```text
python3 .workflow/scripts/state.py resource \
  --id <ID> --kind fifo --path <absolute-path> \
  --owner <program-id> --cleanup-required true
```

复用的既有FIFO使用 `--cleanup-required false` 登记并保留，允许位于本次运行目录外；发送前仍检查所属进程及其实际stdin。资源路径使用绝对路径。

## 4. 场景动作与事件

所有通过 `process_io.py send` 发送的 FIFO 输入都必须先登记场景、步骤和动作：

```text
python3 .workflow/scripts/state.py set-context \
  --id <ID> --scenario <scenario-id> --step <step-id> \
  --pending-action <unique-action-id> --program <program-id>
```

然后主控向该程序子Agent下达带同一 `action_id` 的 `EXECUTE_ACTION`，由子Agent向FIFO/PTY/tmux输入并等待本程序的语义结果。主控不直接操作输入通道。

子Agent先调用：

```text
python3 .workflow/scripts/process_io.py send \
  --id <ID> --run-dir .workflow/state/<ID> \
  --fifo <fifo-path> --program <program-id> \
  --action-id <unique-action-id> --text '<input>'
```

然后由子Agent增量读取所属程序日志。语义完成、失败或硬超时后，子Agent返回结构化回执，主控持久化event；确认动作已结束时再调用：

```text
python3 .workflow/scripts/state.py complete-action \
  --id <ID> --program <program-id> --action-id <unique-action-id> --summary '<result>'
```

使用FIFO时，子Agent调用的 `process_io.py send` 必须同时传入同一 `--program` 和 `--action-id`。`current_context.pending_actions` 按程序保存动作、场景、步骤和实例；同一程序一次一个未完成输入，不同程序可交错执行。跨程序可共享ACTION_ID，`complete-action` 用 `--program` 精确结束其中一个动作，不覆盖其他程序的等待。输入已发送不能直接当作业务完成。

脚本会核对FIFO资源归属、动作、当前PID启动标识及实际stdin通道；部分发送报错且动作保持pending，必须先查日志，不能整条重发。旧V2状态中的单个 `pending_action` 会在读取时兼容转换；更新时同步部署全部脚本，不混用新旧脚本。

跨程序动作使用联合检查点：主控先向相关上下游子Agent分派同一 `action_id` 的 `OBSERVE_CHECKPOINT`，等待必需观察者返回 `SUMMARY: OBSERVER_ARMED`，再通知发起程序子Agent执行动作。子Agent各自读取所属程序日志，主控根据时间、每程序序号和日志偏移重建RPC因果链。

### Agent状态与沉默

程序子Agent在长等待中尽力定期向主控发送 `CONTROLLER_STATUS_V1`。该状态不是硬实时心跳：模型推理、token吞吐和长工具调用可以导致延迟。

只对正在执行任务的Agent计算沉默，idle Agent不需要心跳。活跃任务超过全局 `silence_probe_after_seconds` 只触发无副作用的状态查询/PING，不触发业务失败、Agent替换或动作重发。工具状态显示Agent仍在running/busy时必须继续等待。只有Agent明确结束/失败/不存在，或无法查询且有其他失联证据，才能恢复或替换。

无法确认旧Agent是否仍在工作时，新Agent只能以观察模式核对PID和日志；在旧Agent失效及pending action结果确认前，不得写输入、启动或停止程序。仅AI控制链路无法确认时使用 `ERROR + BUSINESS_STATUS UNKNOWN`，不误判业务 `TIMEOUT/FAIL`。

子 Agent的每次结构化反馈都使用 `state.py event` 持久化。收到多个Agent反馈时，主控按场景步骤、动作ID、`observed_at`、每程序 `source_seq`、日志inode及偏移解释时序，不按消息到达顺序解释。

增量读取和登记事件的关键参数如下；日志轮转或原地截断时，`log-slice` 会从0返回实际范围，`event` 会据此重置该程序游标：

```text
python3 .workflow/scripts/process_io.py log-slice \
  --id <ID> --path <log-path> --inode <previous-inode> --offset <previous-offset>

python3 .workflow/scripts/state.py event \
  --id <ID> --type <event-type> --program <program-id> --agent-id <agent-id> \
  --source-seq <seq> --log-path <log-path> --log-inode <inode> \
  --log-offset-start <start> --log-offset-end <end> --summary '<summary>'
```

## 5. 次数限制

- `service_start.<program>`：每次真正启动前增加，包括第一次；
- `environment_retry`：仅在 `ANALYZING` 中、执行环境恢复重试前增加；
- `test_asset_adjustment`：用户确认后、修改测试资产前在 `ANALYZING` 中增加。

每次操作的结果使用事件记录，不在操作完成后再次增加计数。任何计数返回 `allowed:false` 后都不得继续该类操作；如果存在 `pending_actions`，只允许按程序先从日志确认它们是否已经生效，不得重发。随后必须根据现有证据设置 `TIMEOUT/ERROR/BLOCKED` 等结果并进入清理。

时间限制由观察循环按实际时间检查，恢复时根据state和动作时间计算已耗时间，不重新计时。总运行时限到达后停止新业务动作并进入清理；没有独立watchdog，模型/工具阻塞期间不能保证实时停止。AI控制链路异常不直接判业务失败。业务步骤和检查点继续由模块自然语言资料及skill描述，不强制固定轮询次数或正则。

## 6. 结果与清理

进入清理前设置总体候选结果和独立业务结果：

```text
python3 .workflow/scripts/state.py set-result \
  --id <ID> --status <PASS|FAIL|BLOCKED|ERROR|TIMEOUT> \
  --business-status <PASS|FAIL|NOT_RUN|UNKNOWN> --summary '<summary>'

python3 .workflow/scripts/state.py transition --id <ID> --phase CLEANING_UP
```

逐一处理所有登记实例：

- `reused`：不停止，标记 `PRESERVED`；
- `started_by_workflow`：重新核对PID身份，成功停止标记 `STOPPED`，已退出标记 `ALREADY_EXITED`，失败标记 `FAILED`；
- 必须清理的FIFO：删除后标记 `REMOVED`，失败标记 `FAILED`；
- 明确保留的资源：标记 `RETAINED`。

主控向原程序子Agent分派清理任务，由子Agent根据精确登记信息调用：

```text
python3 .workflow/scripts/process_io.py stop \
  --id <ID> --run-dir .workflow/state/<ID> \
  --program <program-id> --instance-id <program-id#n> --process-group

python3 .workflow/scripts/process_io.py remove-fifo \
  --id <ID> --run-dir .workflow/state/<ID> --fifo <fifo-path>
```

子Agent返回命令结果后，主控再执行下面的 `mark-cleanup`，不得提前标记成功。原Agent已明确失效时，优先创建继承身份和游标的恢复Agent执行清理；只有Agent能力完全不可用的应急情况，主控才能按登记PID身份直接清理，并在报告记录 `CONTROL_TAKEOVER`。

使用 `--process-group` 时，组长退出但仍有成员存活不能标记成功；身份无法确认时记录清理失败，不按进程名扩大停止范围。

示例：

```text
python3 .workflow/scripts/state.py mark-cleanup \
  --id <ID> --program <program-id> --instance-id <program-id#n> \
  --status <STOPPED|ALREADY_EXITED|PRESERVED|FAILED>

python3 .workflow/scripts/state.py mark-cleanup \
  --id <ID> --resource-path <path> --status <REMOVED|RETAINED|FAILED>

python3 .workflow/scripts/state.py complete-cleanup --id <ID>
```

存在未处理项目时 `complete-cleanup` 必须失败。任一清理项为 `FAILED` 时，总体候选结果自动变为 `ERROR`，原业务结论保留在 `business_status`。

## 7. 报告与完成

```text
python3 .workflow/scripts/state.py transition --id <ID> --phase REPORTING
```

报告头中的 `TEST_WORKFLOW_ID`、`MODULE`、`SCOPE`、`STATUS`、`BUSINESS_STATUS` 和 `START_TIME` 必须来自 state。`START_TIME` 等于 `state.created_at`。

报告文件必须直接以 `TEST_WORKFLOW_RESULT_V2` 开头，不要在头部之前添加Markdown标题或代码围栏；头部字段顺序与 `.workflow/config/report-template.md` 完全一致。

写完 `.workflow/reports/<ID>.md` 后：

```text
python3 .workflow/scripts/state.py validate-report --id <ID>
python3 .workflow/scripts/state.py finish --id <ID>
```

`finish` 会再次核对报告内容、哈希、清理状态和候选结果。报告在校验后被修改、清理未完成或 phase 不正确时必须拒绝完成。

## 8. `--resume` 规则

先执行：

```text
python3 .workflow/scripts/state.py resume-plan --id <ID>
```

然后严格按以下顺序恢复：

1. 处理 `unregistered_launch_receipts`，恢复原程序子Agent或创建只读恢复Agent，由它核对进程，主控在STARTING或CLEANING_UP调用 `recover-launch` 补齐进程和资源；其他phase不倒退，存在遗漏时先确定结果进入清理再补录；
2. 根据 `processes_to_verify` 让对应程序子Agent重新核对每个PID、命令、启动标识和存活状态；
3. 根据 `agents_to_resume` 使用 `(agent_id, program_id)` 恢复子Agent及日志游标；旧Agent仍为running/busy时只继续等待；不支持按ID恢复且旧Agent已确认失效时，才创建新Agent并传入同一游标；
4. 如果存在 `pending_actions`，逐程序读取动作之后的日志判断是否已经生效，禁止直接重复发送；
5. 根据 `next_action` 继续当前phase；处于清理或报告阶段时只继续清理或报告，不返回业务执行；
6. 恢复判断和任何状态修正都写入事件。

`state.json + events.jsonl` 是恢复依据，子 Agent对话历史只是辅助信息。

## 9. `--cleanup` 规则

先调用 `resume-plan` 检查启动回执及遗漏资源，按第3节补录后逐项清理；即使触发重试上限也允许补录及登记清理替代Agent。有效但未补齐的回执阻止完成；损坏或归属冲突的回执记为清理失败，保留待人工处理的证据并生成ERROR报告，不能报告清理成功。

- `COMPLETED`：不执行任何停止操作；
- 尚无候选结果：先设置 `ERROR + UNKNOWN`；
- 未进入清理：transition到 `CLEANING_UP`；
- 已在清理：继续未完成项目；
- 已在报告：不得倒退phase，只报告既有清理结果；
- 对所有登记实例和资源逐项恢复对应程序子Agent并执行第6节协议，随后继续生成报告并finish。
