# 模块接入目录

一个模块对应一个目录：

```text
.workflow/modules/<module>/TESTING.md
```

接入新模块时：

1. 运行 `/test-module-init <module>`，或复制 `_template/TESTING.md`；
2. Claude Code 从内网真实代码、CMake、配置和测试中填写可确认内容；
3. 模块负责人确认服务关系、测试场景、日志位置和风险项；
4. 所有必要项明确后，运行 `/test-module <module>`。

## 必须统一的内容

- `TESTING.md` 的基本章节；
- 测试场景标识；
- 最终报告头格式。

## 不强制统一的内容

- 测试使用 C++、gtest、YAML 或其他实现；
- 是否存在模块专用 Skill；
- 是否存在辅助脚本；
- 模块详细报告正文的组织方式。

模块专用文件可以放在模块目录下，例如：

```text
.workflow/modules/<module>/
├── TESTING.md
├── SKILL.md              # 可选
├── cases/                # 可选
└── scripts/              # 可选，仅在确有必要时使用
```
