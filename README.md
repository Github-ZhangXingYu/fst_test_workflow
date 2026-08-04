# FST Claude Code 模块业务测试工作流

本仓库提供一套嵌入 FST 项目、由内网 Claude Code 驱动的业务回归测试工作流。

它关注的是：

- 拉起某个模块所需的最小业务系统；
- 复用已经运行的服务；
- 启动缺少的服务并运行现有测试程序；
- 结合测试输出和服务日志判断结果；
- 经用户确认后调整不合适的测试；
- 停止本次启动的服务并生成标准报告。

它不以函数级 gmock 或覆盖率为主要目标。

## 快速入口

```text
/test-module-init <模块>
/test-module <模块> [测试范围]
```

详细说明：

- [项目背景](PROJECT_BACKGROUND.md)
- [集成指南](INTEGRATION_GUIDE.md)
- [模块接入规范](.workflow/modules/README.md)
- [结果格式](.workflow/standards/RESULT_FORMAT.md)
