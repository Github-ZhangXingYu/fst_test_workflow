# test-workflow 生命周期协议

以下命令从 FST 根目录执行。`<ID>` 是完整运行 ID。主控唯一写入 state、事件和报告，直接使用脚本控制本次程序。可按需委托只读观察和分析。

## 1. 准备和阶段

```text
# 新运行按 modules/README.md 选择下列一条 new 命令
python3 .workflow/scripts/state.py new --module <module> --suite <default或套件名> --scope <default|acceptance|scenario:id|custom:name>
python3 .workflow/scripts/state.py new --module <module> --special --scope custom:<name>
python3 .workflow/scripts/state.py transition --id <ID> --phase DISCOVERING
python3 .workflow/scripts/state.py transition --id <ID> --phase PLANNING
```

保存输出的 ID 和配置路径。已知范围内可补用例、修现有测试程序的小问题、执行已确认的最小编译。专项测试按 [special-test.md](special-test.md) 先写方案再开发工具。改变业务预期或超出运行授权时提交具体缺口，尽量继续独立工作。

阶段用于记录主要进展和支持恢复。启动后按场景进入 WAITING_READY、INTERACTING、VERIFYING 或 ANALYZING。分析可从当前阶段做，只有工作形态变化才切换阶段。需要用户决策且后续工作被阻塞时，可进入 WAITING_USER，记录原因并返回原阶段或清理。不论测试结果如何，最终设置结果、清理、报告，再调用 finish。

## 2. 计划与执行 .case

用例格式见模块 README。正式套件可沿用 TESTING.md 及已确认的资产。准备阶段按选中的配置规划结构化用例。专项测试至少规划一个含业务 EXPECT 的用例。

```text
python3 .workflow/scripts/state.py plan-cases --id <ID> <case-file> [<case-file> ...]
python3 .workflow/scripts/state.py case-progress --id <ID>
```

完成准备和用例规划后，运行 `python3 .workflow/scripts/state.py transition --id <ID> --phase STARTING`，按第 3 节启动场景需要的程序。按文件内顺序执行。修复后确需重跑时，先核对前一轮未完成动作和测试数据，再用 `plan-cases --retry` 开新尝试。旧快照、失败和证据保留。只重新规划受影响的用例。

对于 SEND，用用例 ID 和 SEND 步骤 ID 登记；再给相同程序发该行输入。普通交互和旧场景沿用相同的动作登记协议。

```text
python3 .workflow/scripts/state.py set-context --id <ID> --scenario <case-id> \
  --step <step-id> --program <program-id> --pending-action <unique-action-id>
python3 .workflow/scripts/process_io.py send --id <ID> --run-dir .workflow/state/<ID> \
  --fifo <fifo-path> --program <program-id> --action-id <unique-action-id> --text='<exact input>'
```

结构化 SEND 的脚本会匹配快照中的目标和输入。成功写入后留下回执。一次发完整的一行；菜单和后续输入按程序实际提示拆分。涉及下游的动作提前记日志游标，按本次业务 ID、回执及时间窗口判断。EXPECT 读取配置的日志、查询或回调，记录实际值和可定位的证据。

```text
python3 .workflow/scripts/state.py record-check --id <ID> --case <case-id> --step <expect-id> \
  --status <PASS|FAIL|UNKNOWN> --evidence '<actual values and where to find them>'
python3 .workflow/scripts/state.py complete-action --id <ID> --program <program-id> \
  --action-id <unique-action-id> --summary '<what the program did>'
```

同一程序同一时刻一个未完成输入。确认本次输入的实际结果后登记完成。证据不足时说明原因；已有效执行而预期不符才判业务失败。不会运行的步骤在报告中写明原因。已写入和业务成功是两处不同的证据。

## 3. 启动、登记和日志

启动或复用按当前场景选择实际依赖。新启动先在 STARTING 中增加 `service_start.<program>` 计数，再使用前台二进制命令。

```text
python3 .workflow/scripts/state.py increment --id <ID> --counter service_start.<program-id>
python3 .workflow/scripts/process_io.py launch --id <ID> --run-dir .workflow/state/<ID> \
  --program <program-id> --cwd <working-directory> -- <binary> <args...>
```

launch 将 stdout、stderr 捕获到 `<program>.console.log`，并先写 `launch.<program>.<pid>.json` 再返回。使用回执里的 PID、Linux 启动标识和命令登记程序。复用前用 `process_io.py inspect --id <ID> --pid <pid>` 核对身份、日志和现有输入。复用已有程序时不增加启动计数。

```text
python3 .workflow/scripts/state.py register-program --id <ID> --program <program-id> \
  --pid <pid> --start-ticks <ticks> --ownership <started_by_workflow|reused> \
  --command '<exact command>' --log-path <path>
python3 .workflow/scripts/state.py resource --id <ID> --kind fifo --path <absolute-path> \
  --owner <program-id> --cleanup-required <true|false>
```

复用的 FIFO 登记为保留。按程序保存日志游标，`process_io.py log-slice` 支持 inode、偏移和有界读取，发现轮转或截断时更新范围。需要持久化游标时可用 `register-agent`、`event`，同一主控 ID 可登记给多个程序。委派时同步给观察者真实窗口和动作 ID。主控在一份事件流中按业务顺序记录有意义的结果。

## 4. 失败与修复

有效的业务失败保留为 FAIL，继续可独立执行的场景。测试资产或环境问题有明确下一步时，在执行恢复操作前增加对应计数。

```text
python3 .workflow/scripts/state.py increment --id <ID> --counter environment_retry
python3 .workflow/scripts/state.py increment --id <ID> --counter test_asset_adjustment
```

`workflow.json` 默认每程序启动最多 5 次，环境恢复和测试资产修正各最多 5 次。计数可在准备和运行阶段操作。`allowed:false` 仅耗尽这一类额度，保留其他安全工作。每次修复记原因、改动、证据和复测结果。提早识别资源不足、无法解决的阻塞或授权边界，按现有证据收尾。持续按实际时间检查场景与运行总时限，恢复沿用原时间。

## 5. 恢复和清理

`state.py resume-plan --id <ID>` 返回原套件、配置路径或专项计划。按原选择核实现场，缺失或变化影响执行时先查明原因，清理仍按原登记操作。旧 V2 记录没有绑定配置时沿用原模块根目录和原快照，确需重新规划时给 `plan-cases` 传 `--module-config .workflow/modules/<module>/module.json`。

恢复信息还包括当前阶段、用例进度、进程、游标、未完成动作和未登记的启动回执。先核对 PID 与启动标识。在 STARTING 或 CLEANING_UP 用 `state.py recover-launch --id <ID> --receipt <path>` 补登记，重复恢复同一回执不会重复启动。损坏或身份冲突的回执通过清理结果暴露。

- 发现未完成输入时先查回执及业务日志。结构化 SEND 在写入前已经留下意图，`WRITING` 或 `PARTIAL` 表示效果待核实。只有实际证据证明该动作已生效时，用 `state.py reconcile-send --id <ID> --case <case-id> --step <step-id> --evidence '<evidence>'` 登记确认，再继续剩余检查。无法确认时保留证据；需要重跑，先隔离测试数据并确认可安全重测。
- 仍在运行的委派者继续负责自己的工作，确认失效后才交接。只读观察可用于确认当前现场。
- `--cleanup` 依据既有记录收尾。无候选结果时设 ERROR 和 UNKNOWN，已 COMPLETED 则结束，处于 REPORTING 则继续报告。

开始清理前执行 `set-result --id <ID> --status <PASS|FAIL|BLOCKED|ERROR|TIMEOUT> --business-status <PASS|FAIL|NOT_RUN|UNKNOWN> --summary '<summary>'`，再进入 CLEANING_UP。

仅停止工作流启动且 PID 身份匹配的进程，用 `process_io.py stop --id <ID> --run-dir .workflow/state/<ID> --program <program-id> --instance-id <instance-id> --process-group`。复用进程标记 PRESERVED。进程组长退出但还有成员时，按实际身份判断，身份不明时记录失败。使用 `process_io.py remove-fifo` 删除本次登记的 FIFO。每项用 `state.py mark-cleanup` 记录，进程状态用 STOPPED、ALREADY_EXITED、PRESERVED、FAILED，资源状态用 REMOVED、RETAINED、FAILED。逐项处理后执行 `state.py complete-cleanup --id <ID>`。有清理失败时总体变为 ERROR，保留原业务结论。

## 6. 报告和完成

进入 REPORTING，按模板写 `.workflow/reports/<ID>.md`。报告先写 `TEST_WORKFLOW_RESULT_V2` 结果头，再说明运行代码、用例及资产修改、构建、场景结果、修复、步骤证据和清理。报告头以 state 为准。正文注明 state 中创建运行时的 `workflow_version`，缺失填 `UNKNOWN`。若恢复时版本变化，另记当前版本。报告只放脱敏输入和证据位置。

```text
python3 .workflow/scripts/state.py validate-report --id <ID>
python3 .workflow/scripts/state.py finish --id <ID>
```

校验会核对 state、清理、用例必需的回执和检查结果。finish 再校验报告和哈希。故障时提交已证实的结果和未运行事项。仅正式套件的 acceptance 总体 PASS 才将该套件设为 READY。专项保留方案、代码与证据，不更新正式接入状态。
