---
name: test-workflow
description: 选择 FST 测试套件或编写专项测试，执行并输出证据和报告
argument: 模块名、可选 --suite 名称或 --special、测试需求，也支持 --resume 或 --cleanup TEST_WORKFLOW_ID
---

# /test-workflow

```text
/test-workflow --version
/test-workflow <module> [--suite <name> | --special] [测试范围或业务需求]
/test-workflow --resume <TEST_WORKFLOW_ID>
/test-workflow --cleanup <TEST_WORKFLOW_ID>
```

仅查询 `--version` 时直接运行 `python3 .workflow/scripts/state.py --version` 并展示输出，无需模块名，不创建运行或启动主控。

新运行保留用户的套件选择和原始需求，由主控按 `.workflow/modules/README.md` 选择一套资源。无参数沿用默认回归，有明确需求可自动选套件或开发专项测试。`--suite` 指定正式套件，`--special` 明确要求专项，两者互斥。尚未接入也可按具体需求做专项测试。`--resume` 和 `--cleanup` 只按既有运行记录继续。

用 `Agent` 启动一个 `test-workflow-orchestrator`。传入原始参数、规范化范围、模式和已知的需求或代码变更。要求完整读取 `.workflow/config/lifecycle.md` 和选定套件的资料。后台 Agent 可用时记录实际 ID，交互和续跑按该 ID 处理。工具只支持前台时可前台执行。无法创建独立主控时，main 按同一规则承担主控及唯一写入职责，并记录接管；程序控制子 Agent 的可用性不影响常规执行。

主控直接使用脚本管理多个程序，按需派观察或分析 Agent。常规测试资产维护、已有测试程序小改动、按确认的命令编译和有依据的恢复自动完成。收到 `USER_DECISION_REQUIRED` 时，main 转达证据和选项。本次运行目录内开发专项测试工具可自动进行。业务预期变化、新外部依赖、未确认的外部副作用及源码插桩需要用户决定。

结束后展示选定套件或专项 PLAN.md 与代码路径、总体状态、业务状态、测试资产变更、关键证据、清理结论和 `.workflow/reports/<TEST_WORKFLOW_ID>.md`。
