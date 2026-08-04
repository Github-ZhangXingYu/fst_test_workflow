# 模块测试结果格式

执行模块测试的 Claude Code 负责生成报告，测试程序本身不需要实现完整报告。

报告路径：

```text
.workflow/reports/<run_id>_<module>.md
```

## 固定结果头

报告开头必须原样使用以下键名：

```text
FST_MODULE_TEST_RESULT_V1
STATUS: PASS
MODULE: example
SCOPE: default
RUN_ID: 20260731_120000_example
START_TIME: 2026-07-31T12:00:00+08:00
END_TIME: 2026-07-31T12:01:00+08:00
TOTAL: 10
PASSED: 10
FAILED: 0
SKIPPED: 0
SUMMARY: 默认业务场景全部通过
END_FST_MODULE_TEST_RESULT
```

要求：

- 每行一个字段；
- 不修改字段名；
- 无法统计数量时填写 `UNKNOWN`；
- `SUMMARY` 保持单行；
- 固定结果头之后的 Markdown 正文可按模块需要扩展。

## STATUS

| 状态 | 使用条件 |
|------|----------|
| `PASS` | 服务正常，所有已执行业务场景通过 |
| `FAIL` | 测试有效执行，但业务结果不符合预期 |
| `BLOCKED` | 环境、依赖、配置、账号、数据或时段不满足 |
| `ERROR` | 测试程序、接入说明或工作流操作错误 |
| `TIMEOUT` | 服务启动、RPC 或测试执行超时 |
| `CANCELLED` | 用户终止 |

存在多个问题时，选择最能代表本次测试没有成功的状态，并在正文说明其他问题。

## 正文最低要求

1. 运行范围；
2. 测试场景结果；
3. 服务复用、启动和停止情况；
4. 测试输出及服务日志原始路径；
5. 失败分析和关键证据；
6. 测试调整记录或建议；
7. 未确认事项。
