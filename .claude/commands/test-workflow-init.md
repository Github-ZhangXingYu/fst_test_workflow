---
name: test-workflow-init
description: 调研模块、完成人工确认，并可在确认后直接启动接入验收
argument: 模块名必填；后面可追加给Claude的特殊测试备注
---

# /test-workflow-init

```text
/test-workflow-init <module> [特殊测试备注]
```

init分为“AI调研—人工确认—可选编译—可选验收”。人工确认前不得启动任何服务、测试程序或接入试运行。

## 1. AI环境只读调研

先读取全局配置、两个模块模板，以及已存在的模块资料。调用 `test-workflow-onboarder`，完整传递模块名和备注，并记录工具返回的真实 `agent_id`。

```text
Agent({
  subagent_type: "test-workflow-onboarder",
  description: "调研模块测试接入信息",
  prompt: "用户参数: $ARGUMENTS\n只读调研并按onboarder规则更新接入资料，不启动、不编译、不试运行。"
})
```

“只读”指不改变业务环境：本轮只搜索FST、ant、protocol等同级仓库的源码、CMake、配置和已有测试，检查文件与编译产物是否存在；不得启动程序、执行编译或验证FIFO/PTY。允许且只允许写入两个模块接入草稿文件。

新接入或影响已验收行为的变更生成DRAFT；仅补充不影响行为的备注/说明时保留原状态，返回变更摘要即可，不重复后续确认和验收。需要接入确认时返回：

- `KEY_FACTS`：最小系统、程序依赖、启动命令、工作目录、日志、输入方式、程序Agent归属、语义判据、跨程序检查点、硬超时依据、默认场景和安全策略，附证据来源；
- `BLOCKING_QUESTIONS`：无法从现场确认且会影响编译、启动、交互或结果判断的问题；
- `NON_BLOCKING_TODOS`：不影响接入验收的补充信息；
- `MISSING_BINARIES` 与精确的最小编译方案。
- `REUSABLE_ASSETS`：已有测试 skill/脚本/数据的拟复用项、覆盖范围、执行角色、依赖和必要适配；随关键事实一起确认，不额外逐项审批。没有资产时继续原有流程。

## 2. 人工确认

先向用户展示简短的关键事实确认表，不能只给文件路径。随后对全部阻塞问题使用 `AskUserQuestion` 弹出选项框：

- 每题提供2至3个有依据的候选项，推荐项在前；
- 保留用户自由输入其他看法；
- 问题较多时分成小批次，但不得用“最多5个”隐藏剩余阻塞项。

使用真实 `agent_id` 恢复原onboarder Agent或通过 `SendMessage` 把回答发给它，由它更新 `module.json` 和 `TESTING.md`。非阻塞TODO可以保留并明确展示。

## 3. 缺少编译产物

缺少必要二进制时，展示最小编译方案，包括工作目录、target、完整命令和预期产物，然后使用 `AskUserQuestion`：

- `由AI执行最小编译（推荐）`
- `我自行编译`
- `暂不处理`

只有选择第一项才用原 `agent_id` 把编译授权发送给onboarder Agent。它只编译接入所需target，不做全量构建；编译失败只返回错误和建议，不修改业务代码。选择自行编译或暂不处理且产物仍缺失时，本轮不开始验收。

## 4. 最终确认门槛

阻塞性事实处理后，再次展示最终关键事实和仍保留的非阻塞TODO，并使用 `AskUserQuestion`：

- `确认信息正确（推荐）`
- `需要继续修改`

用户明确确认前，模块保持 `DRAFT`。确认后通知onboarder把状态改为 `UNVERIFIED`；即使保留非阻塞TODO，也不妨碍进入该状态。

## 5. 可选接入验收

状态已为 `UNVERIFIED` 且必要二进制存在时，继续弹出：

- `开始接入验收（推荐）`
- `暂不验收`

选择开始后，无需用户再次输入命令。main立即创建 `test-workflow-orchestrator`，传入模块、`acceptance` 范围和接入资料摘要，并记录主控Agent ID。后续完全遵循 `/test-workflow` 的main转发规则，由独立主控创建程序子Agent、执行生命周期并汇报关键进度。

只有接入验收总体PASS才标记 `READY`；失败、阻塞、错误或超时均保持 `UNVERIFIED`。
