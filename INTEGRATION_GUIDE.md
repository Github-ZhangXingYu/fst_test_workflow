# test-workflow 集成到 FST 的指导

本文件供内网 Claude Code 阅读并执行集成。源工作流仓库与 FST 通常位于同一级目录，例如：

```text
workspace/
├── fst_test_workflow/
├── fst/
├── ant/
└── protocol/
```

开始前先确认源仓库和目标 FST 的绝对路径，不根据当前目录名称猜测。

## 1. 集成范围

只把以下两个目录的工作流能力集成到 FST 根目录：

```text
fst_test_workflow/.claude/  -> fst/.claude/
fst_test_workflow/.workflow/ -> fst/.workflow/
```

不要复制源仓库根目录的：

- `.gitignore`
- `INTEGRATION_GUIDE.md`
- 其他 README、背景说明或源仓库管理文件

不要使用一次递归复制覆盖整个目标目录。FST 中原有 `.claude` 规则和已经接入的模块都属于目标项目内容。

## 2. 合并 `.workflow`

框架维护的内容可以按差异更新：

```text
.workflow/README.md
.workflow/.gitignore
.workflow/config/
.workflow/scripts/
.workflow/modules/_template/
.workflow/modules/README.md
```

目标项目维护的内容必须保留：

```text
.workflow/modules/<实际模块>/
.workflow/state/
.workflow/reports/
```

更新已集成版本时，先比较再替换框架文件；不得覆盖实际模块的 `module.json`、`TESTING.md`、本地配置或历史运行产物。

## 3. 语义融合 `CLAUDE.md`

如果 `fst/.claude/CLAUDE.md` 已存在，必须执行语义融合，不能覆盖，也不能把源文件全文简单追加到末尾：

1. 在读取结果或系统临时目录中保留目标 `CLAUDE.md` 原文用于核对，不在 FST 中留下 `.bak` 等备份文件；
2. 完整读取源、目标两份文件；
3. 以 FST 已有的项目事实、构建规范、安全规则和团队约定为主；
4. 把 test-workflow 的命令、模块接入、Agent编排、FIFO/日志、强制生命周期、状态、报告和职责边界分别合并到目标文件中相应章节；
5. 已有测试章节语义相同则去重并更新，不制造第二套重复规则；
6. 发现事实冲突时不要自行选择，向用户列出冲突后再处理；
7. 再次集成时识别已经存在的 test-workflow 规则，只更新变化部分，保证幂等；
8. 完成后展示 diff 摘要，说明新增、更新、保留和待确认内容。

如果目标没有合适章节，可以新建一个紧凑的“测试工作流（test-workflow）”章节，但仍应与目标原有内容去重。

## 4. 合并 `.claude` 其他内容

- `commands/test-workflow*.md` 和 `agents/test-workflow-*.md` 使用统一前缀，逐文件比较后合并；
- 目标存在同名且有本地修改的文件时，不直接覆盖，保留本地事实并合入框架变化；
- `settings.json` 必须按 JSON 结构合并 hooks、permissions 等字段，不能覆盖整个文件；
- PostToolUse hook 已存在时，把 test-workflow 提醒作为独立项加入并去重；
- 不改变目标已有 Claude Code 权限、MCP 和内网工具配置。

## 5. 集成后验证

至少执行以下检查：

1. `git diff` 中没有源仓库根目录文档或 `.gitignore` 被复制进 FST；
2. FST 原有 `CLAUDE.md` 规则仍然存在，没有重复追加整份工作流文档；
3. `/test-workflow-init`、`/test-workflow` 和 `test-workflow-orchestrator` 可以被Claude Code发现；
4. `python3 .workflow/scripts/state.py --help` 可运行；
5. `python3 .workflow/scripts/process_io.py --help` 可运行；
6. `python3 .workflow/scripts/validate_report.py --help` 可运行；
7. `.workflow/config/lifecycle.md` 已存在，且 `/test-workflow` 明确要求完整读取；
8. `.workflow/state/` 与 `.workflow/reports/*.md` 不会污染 git 状态；
9. 执行 `python3 -B -m unittest discover -s .workflow/scripts -p 'test*.py' -v`，检查全部回归结果及跳过项；
10. 确认内网 Claude Code 能委派独立主控。常规运行由主控直接操作程序，按需验证观察 Agent 可用性；
11. 选择一个模块运行 `/test-workflow-init <module>`。复核最小构建目标和运行范围，在实际 Linux 容器验证 FIFO、屏幕日志及选定用例到报告的链路；
12. 对新 `.case` 模块，检查 `case-progress` 的逐步回执。模拟中断时，确认先核对待处理动作，再恢复或清理。

首次集成或 Claude Code 升级后验证实际入口和消息转达。后台模式不可用时可用前台主控，独立主控不可用时由 main 承担相同职责。复用原生 Skill 的模块单独验证其实际调用。Linux FIFO 用例在其他平台明确跳过。

资产接入及ant运行边界见 `.workflow/modules/README.md`。同步更新全部脚本以兼容旧V2单动作状态；保留目标实际模块和 `.claude/skills` 等团队资产，不用源模板覆盖它们。

最后向用户提交集成摘要和目标仓库 diff；不要替用户提交 git commit。
