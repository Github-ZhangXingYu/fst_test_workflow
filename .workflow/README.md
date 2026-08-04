# FST 模块业务测试工作流

本目录保存模块接入说明、报告规范、运行状态和工作流反馈。

## 使用入口

```text
/test-module-init <模块>   # 首次接入：生成 TESTING.md 草案
/test-module <模块>        # 运行模块默认业务测试
/test-module <模块> <范围> # 运行指定测试程序、套件或场景
```

## 接入方式

每个模块至少提供：

```text
.workflow/modules/<模块>/TESTING.md
```

复制 `_template/TESTING.md` 后，由 Claude Code 和模块负责人共同填写。

模块可以继续使用任何适合自己的测试方式：

- C++/GoogleTest RPC 集成测试；
- YAML 或其他数据驱动测试；
- 异步/MQ/行情模拟测试；
- gmock 柜台插件测试；
- 纯 C++ 单元测试；
- 模块已有的专用测试程序。

工作流不强制把所有测试改成同一种形式，只统一接入信息和最终报告头。

## 运行原则

1. Claude Code 读取模块说明和现场代码后直接执行 Linux 命令。
2. 已运行的服务默认复用。
3. 缺少的服务按模块说明启动。
4. 测试结束只停止本次新启动的服务。
5. 服务日志和测试日志保留在各自原目录。
6. Claude Code 根据本次测试时间窗口分析日志并写报告。
7. 测试程序或用例需要调整时，先获得用户确认。

## 目录

```text
.workflow/
├── README.md
├── modules/
│   ├── README.md
│   ├── _template/TESTING.md
│   └── <module>/TESTING.md
├── standards/
│   └── RESULT_FORMAT.md
├── templates/
│   └── module_result.md
├── state/                   # 运行时临时记录，gitignore
├── reports/                 # 模块测试报告，gitignore
└── feedback/                # 工作流本身的内网运行反馈
```

## 当前边界

当前阶段解决“拉起模块最小业务系统并完成回归测试”。

以下能力暂不属于主流程：

- 按函数生成测试；
- 强制覆盖率门槛；
- 为覆盖率自动补测试；
- 用 CodeGraph 决定跨服务业务影响；
- 自动修改生产代码。

接口变更影响分析将在模块接入和运行流程稳定后单独建设。
