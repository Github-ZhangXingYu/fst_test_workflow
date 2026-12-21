# FST 测试工作流

工作流版本见 [VERSION](VERSION)。从工程根目录运行 `python3 .workflow/scripts/state.py --version`，或在 Claude Code 中输入 `/test-workflow --version`。查询版本不会创建测试任务。历史运行使用创建时记录的 `workflow_version`，早期未记录的版本显示为 `UNKNOWN`。

## 使用入口

```text
/test-workflow-init <模块> [--suite <名称>] [特殊测试备注]
/test-workflow <模块> [--suite <名称> | --special] [测试范围或业务需求]
/test-workflow --resume <TEST_WORKFLOW_ID>
/test-workflow --cleanup <TEST_WORKFLOW_ID>
```

只给模块名时执行原默认回归。描述具体需求时，主控优先选择能覆盖目标的 READY 套件。工具不足或尚未接入时，可按[专项测试规则](config/special-test.md)生成本次方案和测试代码。示例中请替换实际模块 ID。

```text
/test-workflow condition
/test-workflow-init condition --suite persistence 接入已有的重启恢复测试工具
/test-workflow condition --suite persistence 验证重启后条件单数据完整
/test-workflow condition 验证加载 MDB 时能否拦截查询，加载完成后能否恢复
/test-workflow account --special 验证隔离环境中 Redis 断连时新登录快速失败及恢复
```

新增套件不影响原套件。专项方案保存在 `.workflow/state/<ID>/PLAN.md`，本次代码、用例和构建说明保存在同目录的 `temporary-suite/`。这些材料随本次运行保留，不自动加入回归。

## 工作方式

main 将工作交给一个独立主控。主控审查和补齐用例、按需构建、直接控制多个程序，并管理状态和报告。并行观察和复杂故障可以按需委派。

所有模块共用的phase、登记、计数、恢复、清理和报告规则由 `.workflow/config/lifecycle.md` 强制约束。业务流程可以灵活，基础生命周期不能由 Claude 临场省略。

已接入模块沿用下列默认套件结构，命名套件在同模块的 `suites/<名称>/` 下沿用相同文件格式。

```text
.workflow/modules/<module>/module.json
.workflow/modules/<module>/TESTING.md
.workflow/modules/<module>/cases/*.case  # 可选的结构化用例
```

init 调研并确认接入范围，按需构建和执行验收。READY 套件可正式测试。新用例用 SEND 与 EXPECT 阶段记录输入回执和核对证据。

模块可以通过可选 `test_assets` 复用已有测试 skill、脚本和数据，原资产保留原位，按场景交给对应Agent加载；没有额外资产的模块沿用原流程。接入规则见 `modules/README.md`。

## 目录

```text
.workflow/
├── config/       # 全局配置、生命周期协议和报告模板
├── modules/      # 模块确定配置与业务测试说明
├── scripts/      # 状态、进程/FIFO/日志及报告校验
├── state/        # <TEST_WORKFLOW_ID>/ 中间状态、事件和临时资源，不提交
└── reports/      # <TEST_WORKFLOW_ID>.md 最终报告，不提交
```

`TEST_WORKFLOW_ID` 已包含模块前缀，例如 `signals_20260717_124300`。

## 责任边界

- 工作流可启动/复用服务、操作测试程序、分析代码和日志；
- 业务结果错误记为 `FAIL` 并报告；
- 总体状态和业务状态分离，清理失败不会覆盖真实业务结论；
- 工作流不修改业务模块代码；
- 自动补齐已有测试程序的小改动和测试用例。运行目录内可自建专项工具。正式新增测试程序、改变业务预期、业务源码插桩或未授权的外部影响需要用户决定；
- 环境恢复、测试资产修正、每程序启动默认各最多 5 次，可在配置中调整；
- 测试结束只停止本次工作流启动的进程。

详细规则由 `.claude/CLAUDE.md`、两个命令文件及模块接入资料共同定义。
