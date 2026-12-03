---
name: test-workflow
description: 审查、构建并执行 FST 模块测试，输出证据和报告
argument: 模块名与可选测试需求，也支持 --resume 或 --cleanup TEST_WORKFLOW_ID
---

# /test-workflow

```text
/test-workflow <module> [测试范围或业务需求]
/test-workflow --resume <TEST_WORKFLOW_ID>
/test-workflow --cleanup <TEST_WORKFLOW_ID>
```

新运行检查 `.workflow/modules/<module>/module.json`。`DRAFT` 先接入，`UNVERIFIED` 只运行 acceptance，`READY` 可正式测试。`--resume` 和 `--cleanup` 按既有运行记录继续。

用 `Agent` 启动一个 `test-workflow-orchestrator`。传入原始参数、规范化范围、模式和已知的需求或代码变更。要求完整读取模块接入资料和 `.workflow/config/lifecycle.md`。后台 Agent 可用时记录实际 ID，交互和续跑按该 ID 处理。工具只支持前台时可前台执行。无法创建独立主控时，main 按同一规则承担主控及唯一写入职责，并记录接管；程序控制子 Agent 的可用性不影响常规执行。

主控直接使用脚本管理多个程序，按需派观察或分析 Agent。常规测试资产维护、已有测试程序小改动、按确认的命令编译和有依据的恢复自动完成。收到 `USER_DECISION_REQUIRED` 时，main 转达证据和选项。新增独立测试程序、业务预期变化、未确认的外部副作用需要用户决定。

结束后展示总体状态、业务状态、测试资产变更、关键证据、清理结论和 `.workflow/reports/<TEST_WORKFLOW_ID>.md`。
