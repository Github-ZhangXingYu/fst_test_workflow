---
name: test-module-init
description: 分析内网真实代码和环境，为指定模块生成测试接入说明草案
argument: 模块名必填
---

# /test-module-init

使用示例：

```text
/test-module-init signalsys
```

启动 `module-onboarder`：

```text
Agent({
  subagent_type: "module-onboarder",
  description: "生成模块测试接入说明",
  prompt: "目标模块: $ARGUMENTS

请读取 .workflow/modules/_template/TESTING.md，
基于 FST、ant、protocol 等内网真实仓库和当前 Linux 环境，
生成 .workflow/modules/<模块>/TESTING.md 草案。
只写有证据的事实；无法确认的内容保留 TODO(模块负责人确认)。
不要启动服务或运行有副作用的业务测试。"
})
```

完成后向用户展示：

- 文档路径；
- 已确认内容摘要；
- 最重要的 TODO（最多 5 个）；
- 是否已经可以运行 `/test-module <模块>`。
