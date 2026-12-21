---
name: test-workflow-init
description: 调研模块、确认运行边界，编译并验收可接入的测试场景
argument: 模块名必填，可用 --suite 名称指定独立套件并追加备注
---

# /test-workflow-init

```text
/test-workflow-init <module> [--suite <name>] [特殊测试备注]
```

## 调研和确认

按 `.workflow/modules/README.md` 定位目标。省略 `--suite` 时维护默认套件。新增命名套件时只在其目录使用原模板，`module` 仍填业务模块名。先查 `python3 .workflow/scripts/state.py suites --module <module>`，参考同模块的编译、依赖和启动经验。读取全局配置、模板及目标资料。用 `test-workflow-onboarder` 调研，工具不可用时由 main 直接调研。读取目标版本的源码、CMake、配置和已有测试，核对实际程序 ID、启动依赖、编译命令、日志、输入模式、就绪和预期。记录可复用的测试资产和初始 `.case` 样例。此阶段只更新模块接入资料和用例草稿。

一次汇报可证实的关键事实和真正阻塞的问题。确认测试环境、执行边界和最小构建方案。程序数随实际需要。已有接入维护说明、补普通样例时，沿用已确认配置。缺失的非阻塞项保留 TODO。新套件或会改变已验收运行方式的接入变更，经确认进入 `UNVERIFIED`。

## 接入验收

用户请求接入验收或已同意本轮验收时，按 `/test-workflow <module> --suite <name> acceptance` 验收指定套件（默认用 `default`）。待编译或已过期的必要产物由主控按已确认目标构建。验收包括真实输入、提示或控制台日志、首个业务场景和清理。确认后的常规编译和已有测试资产小改动由主控处理。验收总体 PASS 后只更新目标套件的状态和验收记录。尚未通过的新增或变更套件保留 `UNVERIFIED` 并提交报告。保持其他套件的文件和状态。
