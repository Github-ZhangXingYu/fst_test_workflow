---
name: test-module
description: 启动模块所需的最小业务系统，运行现有测试并生成标准模块测试报告
argument: 模块名必填；后面可追加测试程序、套件或业务场景
---

# /test-module

使用示例：

```text
/test-module signalsys
/test-module signalsys signal_calc
/test-module conditionsys 条件单删除
```

启动 `test-orchestrator`：

```text
Agent({
  subagent_type: "test-orchestrator",
  description: "执行 FST 模块业务测试",
  prompt: "用户参数: $ARGUMENTS

第一个参数是模块名，其余内容是可选测试范围。
请严格依据 .workflow/modules/<模块>/TESTING.md 和内网现场执行。
已有服务默认复用；测试结束只停止本次启动的服务。
服务日志和测试日志使用模块说明中的真实路径。
最终由你写 .workflow/reports/<run_id>_<module>.md。"
})
```

主对话职责：

1. 转达简短进度和阻塞；
2. 测试代码需要调整时，把 Agent 的方案交给用户确认；
3. 用户确认后再通知 Agent 修改并重跑；
4. 完成时展示状态、摘要和报告路径；
5. 不在 Agent 之外重复启动或停止服务。
