# FST 测试工作流

在 Claude Code 中描述要验证的 FST 业务行为，工作流会选择合适的测试工具、启动或复用服务、核对日志和回报，最后清理现场并生成报告。

**当前版本 [v1.1.0](.workflow/VERSION)** · [安装与升级](INTEGRATION_GUIDE.md) · [模块接入](.workflow/modules/README.md) · [执行流程](.workflow/config/lifecycle.md)

## 开始使用

本仓库维护通用工作流和模块模板。实际模块、测试资源和运行记录保存在目标 FST 工程。首次安装或升级时，按[集成指南](INTEGRATION_GUIDE.md)合并配置。原有模块升级后直接作为默认套件使用，无需重新接入。

日常使用有两个入口。用 `/test-workflow` 运行测试，用 `/test-workflow-init` 接入需要长期复用的测试工具。只想复现一次故障或验证性能时，可以直接运行专项测试。

在已安装工作流的 **FST 工程根目录**打开 Claude Code。把示例中的模块名、路径和运行 ID 换成实际值，每个代码块作为一条消息发送。

| 想做什么 | 命令 |
| --- | --- |
| 确认安装版本 | `/test-workflow --version` |
| 跑默认回归 | `/test-workflow condition` |
| 指定一套已验收的工具 | `/test-workflow account --suite redis_breaker` |
| 继续中断的运行 | `/test-workflow --resume <ID>` |
| 只清理本次运行现场 | `/test-workflow --cleanup <ID>` |

### 复测一个具体问题

```text
/test-workflow condition 暂停一笔反弹回落条件单，修改手数后检查触发价是否被清空。
```

一个模块可以有多套独立验收的测试资源。只给模块名时跑默认套件。写明需求后，AI 优先选择能覆盖需求的已验收套件，工具不足时可自动转为[专项测试](.workflow/config/special-test.md)。每次运行只选一套资源。

### 第一次接入模块

说明工具位置、编译方式、服务启动顺序和一条可手工核对的场景。省略 `--suite` 时接入默认套件。

```text
/test-workflow-init condition
请接入已有条件单客户端和行情模拟器，参考 tests/condition/README.md 中的编译和启动步骤。
验收时插入价格条件单，推送满足条件的行情，检查是否收到对应的触发回报。
```

### 工具已写好，先跑一次专项测试

模块还没接入也可以跑。用 `--special` 明确指定专项，告诉 AI 工具在哪、怎么判断结果。

```text
/test-workflow account --special
请复用 tests/redis_breaker_test/，只在已授权的隔离环境中测试。
对比 Redis 正常、断连、恢复三个阶段的新登录耗时和返回结果。
结合熔断日志，验证断连时能否快速拒绝新登录、恢复后能否正常登录。测完恢复环境。
```

### 看报告，确认实际跑了什么

报告在 `.workflow/reports/<ID>.md`，同一运行 ID 的过程文件在 `.workflow/state/<ID>/`。

| 想确认什么 | 去哪里看 |
| --- | --- |
| 业务是否通过 | 看报告的 `BUSINESS_STATUS` 和场景证据。总体结果看 `STATUS`。 |
| 是否走了专项 | `state.json` 里 `"special": true` 表示专项，`suite` 记录正式套件名。 |
| 专项怎么测的 | `PLAN.md` 写明方案，`temporary-suite/` 存放本次配置、用例和新增工具。复用的原工程可以保留在原处。 |

### 把跑通的专项接成正式套件

专项不会自动加入回归。想长期复用这套工具和用例，在保存了上次运行记录的工作区里接入。

```text
/test-workflow-init account --suite redis_breaker
请将 Redis 熔断专项测试接入为正式套件，复用 tests/redis_breaker_test/。
上次成功的运行记录在 .workflow/state/account_20261222_100000/。
请参考上次的测试方案、编译运行方式、用例和验证结果完成接入，确认环境后执行验收。
```

验收通过、状态为 `READY` 后，用下面的命令复测。只写 `/test-workflow account` 仍只跑默认套件。

```text
/test-workflow account --suite redis_breaker
```

## 仓库结构

| 目录 | 用途 |
| --- | --- |
| [`.claude/`](.claude/) | Claude Code 命令、主控和辅助 Agent |
| [`.workflow/`](.workflow/README.md) | 运行规则、模块模板、状态管理、进程控制和报告校验 |
| [`docs/`](docs/) | [v1.0.0 项目手册](docs/fst-test-workflow-v1.0.0.pdf)，用于查阅早期架构和源码。多套件和专项测试见当前文档 |
| [`tools/package.py`](tools/package.py) | 从已提交的文件生成 FST 安装和升级包 |

## 维护和打包

在**本仓库根目录**用 Python 3 执行回归测试。完整的 FIFO 交互测试需要 Linux 和 `/proc`。

```sh
python3 -B -m unittest discover -s .workflow/scripts -p 'test*.py' -v
```

发布工作流新版本时，同步更新 [VERSION](.workflow/VERSION)、本页和集成指南的版本差异，给发布提交打 `v<版本号>` 标签。提交后使用支持 `git archive --mtime` 的 Git 打包。

```sh
python3 tools/package.py
```

升级包保存在 `../_pack/fst_test_workflow_v<版本号>_<YYYYMMDD>.zip`，不含 Git 历史。解压后按集成指南合并 `.claude/` 和 `.workflow/`，随包的指南及 PDF 留作参考。试打包在临时目录验证，测完即清理。
