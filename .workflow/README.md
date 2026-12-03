# FST 测试工作流

## 使用入口

```text
/test-workflow-init <模块> [特殊测试备注]
/test-workflow <模块> [测试范围或业务需求]
/test-workflow --resume <TEST_WORKFLOW_ID>
/test-workflow --cleanup <TEST_WORKFLOW_ID>
```

## 工作方式

main 将工作交给一个独立主控。主控审查和补齐用例、按需构建、直接控制多个程序，并管理状态和报告。并行观察和复杂故障可以按需委派。

所有模块共用的phase、登记、计数、恢复、清理和报告规则由 `.workflow/config/lifecycle.md` 强制约束。业务流程可以灵活，基础生命周期不能由 Claude 临场省略。

模块接入信息由两部分组成：

```text
.workflow/modules/<module>/module.json
.workflow/modules/<module>/TESTING.md
.workflow/modules/<module>/cases/*.case  # 可选的结构化用例
```

init 调研并确认接入范围，按需构建和执行验收。READY 模块可正式测试。新用例用 SEND 与 EXPECT 阶段记录输入回执和核对证据。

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
- 自动补齐已有测试程序的小改动和测试用例。新建测试程序或改变既有业务预期需要用户决定；
- 环境恢复、测试资产修正、每程序启动默认各最多 5 次，可在配置中调整；
- 测试结束只停止本次工作流启动的进程。

详细规则由 `.claude/CLAUDE.md`、两个命令文件及模块接入资料共同定义。
