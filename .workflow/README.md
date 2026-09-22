# FST 测试工作流

## 使用入口

```text
/test-workflow-init <模块> [特殊测试备注]
/test-workflow <模块> [测试范围或业务需求]
/test-workflow --resume <TEST_WORKFLOW_ID>
/test-workflow --cleanup <TEST_WORKFLOW_ID>
```

## 工作方式

main创建独立测试主控Agent并只转交用户决定与关键进度。主控Agent负责全局时序和state；每个程序默认由独立子Agent负责启动/复用、FIFO/PTY、日志、语义等待和停止。跨程序问题由主控组织联合检查点和失败分析。

所有模块共用的phase、登记、计数、恢复、清理和报告规则由 `.workflow/config/lifecycle.md` 强制约束。业务流程可以灵活，基础生命周期不能由 Claude 临场省略。

模块接入信息由两部分组成：

```text
.workflow/modules/<module>/module.json
.workflow/modules/<module>/TESTING.md
```

init先完成AI调研和人工确认，可按用户选择执行最小编译并直接开始接入验收。正式测试只对READY模块开放。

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
- 测试程序和测试用例仅在用户确认后调整；
- 测试结束只停止本次工作流启动的进程。

详细规则由 `.claude/CLAUDE.md`、两个命令文件及模块接入资料共同定义。
