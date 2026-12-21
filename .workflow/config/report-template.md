TEST_WORKFLOW_RESULT_V2
TEST_WORKFLOW_ID: <module_YYYYMMDD_HHMMSS>
STATUS: <PASS|FAIL|BLOCKED|ERROR|TIMEOUT>
BUSINESS_STATUS: <PASS|FAIL|NOT_RUN|UNKNOWN>
MODULE: <module>
SCOPE: <default|acceptance|scenario:id|custom:name>
CODE_REVISION: <git-commit-and-dirty-state|UNKNOWN>
START_TIME: <ISO-8601>
END_TIME: <ISO-8601>
TOTAL: <number|UNKNOWN>
PASSED: <number|UNKNOWN>
FAILED: <number|UNKNOWN>
SKIPPED: <number|UNKNOWN>
SUMMARY: <单行摘要>
END_TEST_WORKFLOW_RESULT

# `<module>` 测试工作流报告

## 测试需求与代码分析

- 工作流版本（创建时的 `workflow_version`，旧记录缺失填 `UNKNOWN`）：
- 用户需求：
- 所选套件、配置路径和选择依据：
- 专项测试附 `.workflow/state/<ID>/PLAN.md`、`temporary-suite/`、实际执行与方案的差异、工况命中证据、工具退出码及环境恢复结果。常规测试省略此项。
- 代码版本/改动：
- 受影响的 RPC 与业务场景：

## 场景结果

| 场景 | 结果 | 关键证据 |
|------|------|----------|
| | | |

结构化场景附逐步结果。SEND 引用实际发送回执，EXPECT 写实际值与证据位置。未执行的步骤说明原因。

## 程序与时序

| 程序 | 处理方式 | Agent ID | 启动/复用 | 就绪 | 停止/保留 |
|------|----------|----------|-----------|------|-----------|
| | `reused / started_by_workflow` | | | | |

## 交互记录

| 时间 | 程序 | 输入/动作摘要 | 观察结果 |
|------|------|---------------|----------|
| | | | |

不得在报告中记录密码、token、真实账号或其他敏感输入原文。

## 日志与证据

| 程序 | 日志路径 | 本次分析范围 | 关键位置 |
|------|----------|--------------|----------|
| | | | |

## 问题与分析

无，或填写业务失败、环境阻塞、测试资产问题、工作流错误或超时。业务失败只记录和报告，不修改业务模块代码。

- 最后成功的跨程序检查点：
- 首个缺失或失败的检查点：
- 根因确定性：`CONFIRMED / LIKELY / UNDETERMINED / 不适用`
- 缺失证据或最小可观测性改进：

## 测试资产调整

### 本次复用的资产（无则填无）

| 实际路径/调用名称 | 用途与场景 | 执行角色/Agent ID | 原生调用或资料/脚本适配 | 版本（已知时）与证据 |
|------------------|------------|-------------------|------------------------|--------------------|
| | | | | |

### 本次调整和复测

无，或填写调整的用例、测试程序、构建结果、修复次数及前后两次证据。

## 清理结果

- 本次启动并已停止的程序：
- 测试前已运行并保持不变的程序：
- 清理失败：

## 未确认事项

- 无
