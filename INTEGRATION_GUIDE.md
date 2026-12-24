# FST 测试工作流 v1.1.0 安装与升级指南

## v1.1.0 相对 v1.0.0 的变化

`v1.0.0` 对应内网已使用的稳定基线（`1dba95d`，2026-12-03）。当时尚无版本文件。`v1.1.0`（2026-12-21）兼容原模块、原命令和 V2 运行记录，无需重新接入。

| 场景 | v1.0.0 | v1.1.0 |
|---|---|---|
| 同一模块有多套工具 | 在一份模块资料中管理 | 原模块作为 `default`，新增 `--suite`，可分开接入和验收 |
| 日常测试 | 按模块运行 | 原命令仍可用，主控还能根据需求选择合适的套件 |
| 需要新测试程序 | 提交用户决定 | 可用 `--special` 或按需进入专项，参考已有工程经验，先写 PLAN.md，再在本次运行目录开发工具 |
| 尚未接入的模块 | 先接入 | 有明确需求、可核实运行条件时可直接开展专项测试 |
| 恢复与证据 | 用例快照和回执 | 增加套件选择、专项方案及断言检查，保留创建运行时的工作流版本 |

## 识别版本

从源包和目标 FST 根目录分别查看 `.workflow/VERSION`。新版还可运行 `python3 .workflow/scripts/state.py --version` 或 `/test-workflow --version`。版本文件记录工作流版本，`schema_version` 和 `TEST_WORKFLOW_RESULT_V2` 表示数据格式。`CODE_REVISION` 仍指被测业务代码。

旧工程缺少版本文件时，按实际脚本、模块和历史记录判断升级起点，不直接认定为 v1.0.0。相同版本仍要核对本地差异。目标版本更高时停止降级并列明差异。

## 开始前

本文件供内网 Claude Code 阅读并执行集成。源工作流仓库与 FST 通常位于同一级目录，例如：

```text
workspace/
├── fst_test_workflow/
├── fst/
├── ant/
└── protocol/
```

开始前先确认源仓库和目标 FST 的绝对路径，不根据当前目录名称猜测。压缩包请先解到目标工程以外，确认能看到隐藏目录 `.claude/` 和 `.workflow/`。下文的检查命令从目标 FST 根目录执行。

## 安装还是升级

- 先检查目标的工作流命令、脚本、`.workflow/modules/`、`.workflow/state/` 和 `.workflow/reports/`。已有其中任一项时按升级处理，包括只剩模块资料的工程。首次安装可直接从第 1 节开始。
- 升级前记录当前分支、已有改动、各模块 ID、路径、状态、最近验收记录、用例与本地覆盖文件。保留可恢复的原框架文件和本地改动，不把敏感配置复制到报告或提交中。若同一工作区有正在执行的主控，等它结束或暂停到可恢复位置后再替换脚本。
- **已有模块无需重新接入。** 原 `.workflow/modules/<module>/` 直接作为 `default`。原 `module.json`、`TESTING.md`、`cases/`、Markdown 场景、技能和相对引用继续生效。原 READY 仍可运行，DRAFT 和 UNVERIFIED 保持原阶段。不要批量运行 init、降级状态、移动到 `suites/default/` 或替换为模板。
- 逐套核对目录名、`module`、`status` 和实际文件。可按已有资料补充可选的 `use_for`，缺失时仍可从 TESTING.md 选择。仅合并已确认的通用规则更新，不改业务判据和运行边界。遇到旧资料缺失、ID 冲突、已有同名子目录或本地定制，只报告受影响项并单独处理。仅实际运行方式变化的套件需要重新确认和验收。
- 已暂停的旧 V2 运行没有套件字段时，沿用原模块和已有用例快照。不能重建 ID 或重放未核实的输入。升级检查只读 `resume-plan`，不自动续跑或清理。

## 1. 集成范围

只把以下两个目录的工作流能力集成到 FST 根目录：

```text
fst_test_workflow/.claude/  -> fst/.claude/
fst_test_workflow/.workflow/ -> fst/.workflow/
```

升级包附带本指南和 [v1.0.0 项目手册](docs/fst-test-workflow-v1.0.0.pdf)，供内网查阅。手册对应历史版本，安装和升级以本指南及源包中的工作流文件为准。

根目录 `README.md`、`INTEGRATION_GUIDE.md`、`.gitignore`、`docs/` 和 `tools/` 均留在源端。不要将这些文件或目录复制到 FST。

不要使用一次递归复制覆盖整个目标目录。FST 中原有 `.claude` 规则和已经接入的模块都属于目标项目内容。

## 2. 合并 `.workflow`

框架维护的内容按差异更新，同步完整脚本集及新增的 `config/special-test.md`。

```text
.workflow/VERSION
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

同步完成框架代码和规则后再更新 `.workflow/VERSION`，避免只改版本号。若回退本次升级，版本文件也要恢复到原状态。

对 `config/workflow.json` 逐字段合并。保留原路径、限额和项目限制。新版 `allow_run_local_test_programs` 只用于本次运行目录内的临时工具，正式新增测试程序仍沿用 `new_test_program_requires_confirmation`。原项目如明确禁止自动写临时程序，保留限制。核对忽略规则覆盖 `state/` 和报告。勿覆盖实际模块或历史运行产物。

## 3. 语义融合 `CLAUDE.md`

如果 `fst/.claude/CLAUDE.md` 已存在，必须执行语义融合，不能覆盖，也不能把源文件全文简单追加到末尾：

1. 在读取结果或系统临时目录中保留目标 `CLAUDE.md` 原文用于核对，不在 FST 中留下 `.bak` 等备份文件；
2. 完整读取源、目标两份文件；
3. 以 FST 已有的项目事实、构建规范、安全规则和团队约定为主；
4. 把 test-workflow 的命令、模块接入、Agent编排、FIFO/日志、强制生命周期、状态、报告和职责边界分别合并到目标文件中相应章节；
5. 已有测试章节语义相同则去重并更新，不制造第二套重复规则；
6. 发现事实冲突时不要自行选择，向用户列出冲突后再处理；
7. 识别并更新旧版“所有新增程序都需确认”和“未接入只能先 init”的通用规则，包括模块说明里从旧模板复制的文字。保留项目特有的严格限制。重复升级不追加重复段落；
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

1. 检查 `git status` 和 `git diff`，确认没有把源仓库的根目录文档、PDF、打包工具或根目录 `.gitignore` 复制进 FST。
2. FST 原有 `CLAUDE.md` 规则仍然存在，没有重复追加整份工作流文档；
3. `/test-workflow-init`、`/test-workflow` 和 `test-workflow-orchestrator` 可以被Claude Code发现；
4. `python3 .workflow/scripts/state.py --help` 可运行，`python3 .workflow/scripts/state.py --version` 输出 `fst_test_workflow 1.1.0`，与源包和目标的 `.workflow/VERSION` 一致。汇报升级前后版本。
5. `python3 .workflow/scripts/process_io.py --help` 可运行；
6. `python3 .workflow/scripts/validate_report.py --help` 可运行；
7. `.workflow/config/lifecycle.md` 已存在，且 `/test-workflow` 明确要求完整读取；
8. `.workflow/state/` 与 `.workflow/reports/*.md` 不会污染 git 状态；
9. 执行 `python3 -B -m unittest discover -s .workflow/scripts -p 'test*.py' -v`，检查全部回归结果及跳过项；
10. 确认内网 Claude Code 能委派独立主控。常规运行由主控直接操作程序，按需验证观察 Agent 可用性；
11. 对照升级前的清单，逐模块查看 `python3 .workflow/scripts/state.py suites --module <module>`。核对原套件为 `default`、状态未变、命名套件独立可见，检查 error 项。核对实际模块、用例、历史状态和报告的文件差异，未授权变更须撤回本次修改。对未完成的 V2 运行检查 `python3 .workflow/scripts/state.py resume-plan --id <ID>`；
12. 复查一次合并，确认不会产生重复 hook 或重复指令。列出升级前后套件和已通过、跳过、未验证的项目。升级验证失败时只恢复本轮变动的框架文件或合并片段，保留用户改动、实际模块及运行现场。

## 6. 业务冒烟验证

仅在测试环境和执行范围已获授权时运行。未授权时完成上述静态和脚本检查并列出待验项。

- 升级已有模块时，直接用 `/test-workflow <module> scenario:<已有低风险场景ID>` 复测一条已知用例，确认仍选中 default、程序输入及日志正常、报告和清理完成。无需重新 init。新套件可用 `/test-workflow-init <module> --suite <name> [备注]` 单独接入。
- 首次安装且没有模块时，用 `/test-workflow-init <module>` 接入首套资源，核对构建、FIFO、控制台日志、业务场景与清理。
- 验证专项时，用 `/test-workflow <module> --special <低风险的具体需求>` 核对先写 PLAN.md，再在 temporary-suite/ 开发代码，证据和方案进入报告，正式套件状态保持不变。对结构化用例检查 `case-progress` 的逐步回执。模拟中断时先核实未完成动作。

首次集成或 Claude Code 升级后验证实际入口和消息转达。后台模式不可用时可用前台主控，独立主控不可用时由 main 承担相同职责。复用原生 Skill 的模块单独验证其实际调用。Linux FIFO 用例在其他平台明确跳过。

资产接入及ant运行边界见 `.workflow/modules/README.md`。同步更新全部脚本以兼容旧V2单动作状态；保留目标实际模块和 `.claude/skills` 等团队资产，不用源模板覆盖它们。

最后向用户展示集成摘要和目标仓库 diff，不自动提交 git commit。

## 维护者打包约定

在独立的 `fst_test_workflow` 仓库中维护 `.workflow/VERSION`，采用 `主版本.次版本.修订号`，分别用于不兼容变更、兼容新增功能和兼容修复。更新本指南的版本差异和校验示例。提交后用 `v<版本号>` 标记对应提交。

在独立仓库根目录运行 `python3 tools/package.py`。脚本从 HEAD 读取版本和文件，按本机打包日期生成 `../_pack/fst_test_workflow_v<版本号>_<YYYYMMDD>.zip`。压缩包只包含工作流框架、本指南和项目手册，不包含 Git 历史、实际业务模块或运行数据。
