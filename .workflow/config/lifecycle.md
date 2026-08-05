# test-workflow 生命周期协议

本协议约束所有模块共同的运行登记、计数、恢复、清理和报告。模块业务步骤仍由 Claude 根据 `TESTING.md` 和现场日志判断，但不得绕过本协议。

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

`process_io.py launch` 会先在本次state目录写入 `launch.<program>.<pid>.json` 回执。主控必须立即根据回执执行 `register-program`；如果主会话在两步之间中断，`resume-plan` 会把它列入 `unregistered_launch_receipts`，恢复时先核对并补登记。

创建程序控制子 Agent 后，使用工具实际返回的 `agent_id` 登记。一个 Agent管理多个简单程序时，每个程序都要单独登记：

```text
python3 .workflow/scripts/state.py register-agent \
  --id <ID> --agent-id <agent-id> --program <program-id> \
  --source-seq 0 --log-path <path> --log-inode <inode> --log-offset <offset>
```

状态按 `(agent_id, program_id)` 分别保存序号和日志游标。子 Agent内部也必须为每个程序维护独立 `source_seq`。

FIFO 等需要删除的资源必须登记：

```text
python3 .workflow/scripts/state.py resource \
  --id <ID> --kind fifo --path <absolute-or-run-relative-path> \
  --owner <program-id> --cleanup-required true
```

控制台补充日志等需要保留的产物可以登记为 `--cleanup-required false`。

## 4. 场景动作与事件

所有通过 `process_io.py send` 发送的 FIFO 输入都必须先登记场景、步骤和动作：

```text
python3 .workflow/scripts/state.py set-context \
  --id <ID> --scenario <scenario-id> --step <step-id> \
  --pending-action <unique-action-id> --program <program-id>
```

然后才能向 FIFO/PTY/tmux 输入。日志确认动作完成后：

```text
python3 .workflow/scripts/process_io.py send \
  --id <ID> --run-dir .workflow/state/<ID> \
  --fifo <fifo-path> --program <program-id> \
  --action-id <unique-action-id> --text '<input>'
```

之后调用：

```text
python3 .workflow/scripts/state.py complete-action \
  --id <ID> --action-id <unique-action-id> --summary '<result>'
```

使用FIFO时，`process_io.py send` 必须同时传入同一 `--program` 和 `--action-id`。`pending_action` 会绑定程序，脚本会核对程序、FIFO资源和动作，不匹配时拒绝输入。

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

每次操作的结果使用事件记录，不在操作完成后再次增加计数。任何计数返回 `allowed:false` 后都不得继续该类操作；如果存在 `pending_action`，只允许先从日志确认它是否已经生效，不得重发。随后必须根据现有证据设置 `TIMEOUT/ERROR/BLOCKED` 等结果并进入清理。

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

工作流自有进程和FIFO分别通过精确登记信息处理：

```text
python3 .workflow/scripts/process_io.py stop \
  --id <ID> --run-dir .workflow/state/<ID> \
  --program <program-id> --instance-id <program-id#n> --process-group

python3 .workflow/scripts/process_io.py remove-fifo \
  --id <ID> --run-dir .workflow/state/<ID> --fifo <fifo-path>
```

根据命令返回结果再执行下面的 `mark-cleanup`，不得提前标记成功。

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

写完 `.workflow/state/<ID>/report.md` 后：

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

1. 处理 `unregistered_launch_receipts`，核对仍存活的进程并补做 `register-program`；
2. 根据 `processes_to_verify` 重新核对每个PID、命令、启动标识和存活状态；
3. 根据 `agents_to_resume` 使用 `(agent_id, program_id)` 恢复子 Agent及日志游标；不支持按ID恢复时，创建新Agent并传入同一游标；
4. 如果存在 `pending_action`，先读取动作之后的日志判断它是否已经生效，禁止直接重复发送；
5. 根据 `next_action` 继续当前phase；处于清理或报告阶段时只继续清理或报告，不返回业务执行；
6. 恢复判断和任何状态修正都写入事件。

`state.json + events.jsonl` 是恢复依据，子 Agent对话历史只是辅助信息。

## 9. `--cleanup` 规则

- `COMPLETED`：不执行任何停止操作；
- 尚无候选结果：先设置 `ERROR + UNKNOWN`；
- 未进入清理：transition到 `CLEANING_UP`；
- 已在清理：继续未完成项目；
- 已在报告：不得倒退phase，只报告既有清理结果；
- 对所有登记实例和资源逐项执行第6节协议，随后继续生成报告并finish。
