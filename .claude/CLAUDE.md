# FST 测试工作流（test-workflow）

`/test-workflow --version` 查询当前安装版本。`/test-workflow-init <module> [--suite <名称>] [备注]` 接入套件。`/test-workflow <module> [--suite <名称> | --special] [需求]` 支持自动选择、指定套件或专项测试。已有运行可用 `/test-workflow --resume <ID>` 或 `/test-workflow --cleanup <ID>`。

## 接入和测试资产

默认套件沿用 `.workflow/modules/<module>/`，其他套件放在其 `suites/<名称>/` 下，分别验收。`module.json` 记录程序和构建配置，`TESTING.md` 记录业务判据和程序控制卡。有结构化步骤的场景放在 `cases/*.case`，既有 Markdown 场景和已确认 skill 仍可使用。正式套件 DRAFT 只调研，UNVERIFIED 只验收，总体验收通过后该套件才是 READY。详细格式见 `.workflow/modules/README.md`。

主控根据需求和代码差异审查覆盖，直接修正、补充用例和已有测试程序的小改动，并按已确认的最小构建命令编译。已有资产不足或尚未接入时，按 `.workflow/config/special-test.md` 先写本次 PLAN.md，再在运行目录自主新建测试程序。专项测试不改变正式接入状态。改变业务预期、引入新依赖或产生未确认的外部副作用时提交用户决定。业务失败只报告，业务源码插桩需单独明确授权。

## 执行和证据

完整读取 `.workflow/config/lifecycle.md`。主控默认直接使用脚本操作多个程序，并唯一写入 state、事件和报告。每个程序有独立的进程身份、动作和日志游标，同一时刻只有一个输入操作者。并行观察和复杂归因可以按需委派。

ANT 交互程序前台启动，Linux FIFO 控制 stdin，控制台输出写入本次运行目录。按实际提示、日志或查询判断下一步。用例 SEND 先登记动作再发送，EXPECT 写入可回查的证据。恢复时处理未完成动作和启动回执，再继续相应阶段。旧模块可继续使用原有场景说明。

环境恢复、测试资产修正和每程序启动次数由 `.workflow/config/workflow.json` 配置，默认上限各 5 次。额度限制对应操作，安全且独立的场景可以继续。每次失败保留证据和修复原因。总时限按观察循环和实际耗时执行。

最终只清理本次拥有的进程和资源，逐项登记结果。状态和事件在 `.workflow/state/<ID>/`，报告在 `.workflow/reports/<ID>.md`。校验报告和场景证据后才能完成。总体结果与业务结果分别记录。
