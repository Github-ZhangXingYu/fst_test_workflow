---
name: test-workflow
description: 委派独立主控Agent编排模块最小业务系统、交互测试、日志分析和报告
argument: 模块名与可选测试需求；也支持 --resume 或 --cleanup TEST_WORKFLOW_ID
---

# /test-workflow

```text
/test-workflow <module> [测试范围或业务需求]
/test-workflow --resume <TEST_WORKFLOW_ID>
/test-workflow --cleanup <TEST_WORKFLOW_ID>
```

## main 的职责

当前对话 main 只负责启动独立主控Agent、转交用户决定、展示关键进度和最终结果。main 不直接启动或停止程序，不读取长日志，不写state和报告，也不重复主控Agent的分析。

新运行前读取 `.workflow/modules/<module>/module.json` 的状态：

- `DRAFT`：禁止测试，提示先完成 `/test-workflow-init <module>` 的人工确认；
- `UNVERIFIED`：只允许 `acceptance` 接入验收。用户未指定acceptance时，使用 `AskUserQuestion` 询问“执行接入验收 / 取消”；
- `READY`：允许执行用户指定的正式业务测试。

`--resume` 和 `--cleanup` 不受模块当前状态限制，必须根据已有state继续安全处理。

## 创建独立主控Agent

使用 `Agent` 启动 `test-workflow-orchestrator`，传入：

- 用户原始参数；
- 模块和规范化范围；
- `new / resume / cleanup / acceptance` 模式；
- 开发工作流提供的代码改动与需求摘要（如有）；
- 要求完整读取模块资料和 `.workflow/config/lifecycle.md`。

```text
Agent({
  subagent_type: "test-workflow-orchestrator",
  description: "执行FST模块测试工作流",
  run_in_background: true,
  prompt: "用户参数: $ARGUMENTS\n模式、模块、范围和代码改动摘要: <main整理的简短交接>"
})
```

记录工具实际返回的主控 `agent_id`，立即向该ID补发 `ORCHESTRATOR_AGENT_ID: <实际ID>`。主控把该ID传给程序子Agent，以后所有恢复和通信都使用真实ID，不依赖显示名称。

主控Agent会直接创建 `test-workflow-program-controller` 子Agent，并独占写入 `state.json`、`events.jsonl` 和最终报告。若内网版本不支持子Agent继续创建子Agent，主控必须报告能力阻塞；main不得静默退回为完整编排器。

## 用户交互与进度

主控只在以下节点向main发送短消息：计划完成、最小系统就绪或阻塞、场景完成、需要用户决定、清理完成、最终报告完成。

收到 `USER_DECISION_REQUIRED` 时，main 使用 `AskUserQuestion` 弹出主控提供的选项并保留自由输入入口，再把用户回答发送给原主控Agent。测试资产调整、停止既有进程、外部副作用等仍需用户明确同意。

最终向用户展示：总体状态、业务状态、场景摘要、清理结论和 `.workflow/reports/<TEST_WORKFLOW_ID>.md` 路径。
