---
name: test-workflow-init
description: 分析真实代码和环境，为指定模块建立并验收测试工作流接入信息
argument: 模块名必填；后面可追加给 Claude 的特殊测试备注
---

# /test-workflow-init

使用方式：

```text
/test-workflow-init <module> [特殊测试备注]
```

你当前负责模块接入，不执行正式回归测试。先读取：

- `.workflow/config/workflow.json`
- `.workflow/modules/_template/module.json`
- `.workflow/modules/_template/TESTING.md`

如果 `.workflow/modules/<module>/` 已存在，还要完整读取其中的 `module.json` 和 `TESTING.md`，以增量更新方式保留模块负责人已确认的事实与备注。

然后调用 `test-workflow-onboarder`。向它完整传递模块名和备注，要求它：

1. 搜索 FST、ant、protocol 等同级仓库的真实源码、CMake、配置和已有测试；
2. 识别业务 RPC 链路、最小依赖系统、程序角色和启动关系；
3. 核对模块负责人是否已经编译相关服务和测试程序；
4. 分别确认服务日志和测试程序日志，`product/log` 与 `product/bin/log` 只能作为查找提示；
5. 分析每个程序的交互输入、FIFO 可用性以及是否依赖真实 TTY；
6. 识别每个异步步骤的就绪、进度、成功和失败语义检查点；
7. 评估现有测试程序和测试用例是否足以验证业务需求；
8. 生成或更新 `.workflow/modules/<module>/module.json` 与 `TESTING.md`；
9. 只记录有证据的事实，未知项保留 `TODO(模块负责人确认)`；
10. 将本次可选备注写入 `TESTING.md` 的“特殊测试备注”，不要把备注误当成已确认事实。

初始化期间可以检查进程，但不得把“某服务当前正在运行”写成模块事实，也不得据此假设正式测试时仍在运行。未经明确授权，不启动具有业务副作用的完整场景。

完成后向用户简要展示：

- 两个模块文件的路径；
- 已确认的程序、日志和交互方式；
- 最重要的 TODO（最多 5 个）；
- 模块状态是 `DRAFT` 还是 `UNVERIFIED`；
- 建议立即运行 `/test-workflow <module> 接入验收`。

只有完整接入验收通过后，才把 `module.json` 的 `status` 更新为 `READY`。
