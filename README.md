# LedgerGuard AI

仓储费用稽核与异常协同的可运行原型，使用合成业务数据。它将报价、履约和账单关联起来，支持规则复算、证据核对、跨岗位补证、账期检查与结果交接。

LedgerGuard is a local prototype for auditing warehouse service fees and resolving discrepancies with traceable evidence.

## 本地运行

需要 Python 3.13 和 Node.js 22.12 或更新版本。从仓库根目录在 PowerShell 执行：

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.lock.txt
npm.cmd ci --prefix workspaces/live_owner_test_v1/frontend
npm.cmd run build --prefix workspaces/live_owner_test_v1/frontend
.\.venv\Scripts\python.exe run_demo.py
```

macOS 或 Linux 使用 `python3.13 -m venv .venv`、`.venv/bin/python` 和 `npm` 执行相同命令。进入 [演示首页](http://127.0.0.1:50916/product-v6/)，通过「登录试用」选择财务、仓库或主管。端口冲突时可用 `run_demo.py --port 50917` 指定端口。

首次运行会生成合成业务记录，并追加 20 条主管审批待办及仓库补证案例。后续运行沿用本次克隆的数据，初始化可重复执行，数据文件保存在 `outputs/` 下。

默认使用 **Mock 模式**体验 Agent 的完整批量流程，不调用外部模型。使用自己的模型账户时，在当前终端设置 `DEEPSEEK_API_KEY`，再执行 `run_demo.py --agent-provider deepseek`。真实调用受 `AI_MAX_CALLS`（默认 100）和 `AI_MAX_TOTAL_USD`（默认 1 美元）限制；密钥不写入仓库。默认启动不会读取或使用该密钥。

## 岗位 Agent 与审批中心

- **财务 · 稽核案件**：自主核对业务来源与条款，按授权策略完成常规复核；证据冲突、真实性判断和未批准变更转人工。
- **仓库 · 补证任务**：查找分派任务的履约依据，资料齐全时提交补证；缺少现场事实时仅补充实际数量和凭证编号。
- **主管 · 审批中心**：核查版本、财务意见和审批条件，准备签批依据。菜单只保留审批中心、合同报价、服务申请、账期准备及 AI/帮助；关联客户和履约资料可从审批事项打开查看。
- **管理员**：核查账号、岗位权限与资源授权，权限变更继续由管理员确认。

在岗位列表点击「Agent 批量处理」，勾选适用任务并确认执行。结果直接显示停止原因和下一步，区分「待主管签批」「需人工判断」「调查未完成」。格式、引用或必要来源未通过校验时，Agent 最多进行 4 轮有界规划；失败后可以单项重新调查，原报告保留。审批、结案和资金决策不自动执行。

## 演示路线

| 场景 | 从哪里进入 | 可以核对什么 |
| --- | --- | --- |
| 报价版本待确认 | 首页的「调查工作台」 | 规则初筛、Agent 调查回放、人工复核意见 |
| 缺少完工凭证 | 首页的「异常协同」或仓库的「我的补证任务」 | 财务指派、仓库补交、财务采纳新版证据后重新稽核、主管结案 |
| 账期准备 | 财务账号的「账期准备」 | 云帆商贸的已准备账期，以及林序家居的阻断清单 |
| 结果交接 | 财务账号的「结果交接」 | 交接包版本、文件导出及独立记录的模拟回执 |

## 实现

- **FastAPI 与 SQLite** 保存业务对象、版本、岗位权限和操作记录。费用计算由后端规则执行，金额采用十进制定点计算。
- **React、TypeScript 与 Vite** 提供项目介绍、岗位工作台和业务档案。
- **证据核对与岗位 Agent** 根据岗位、任务分派及授权范围查询来源。模型工具只读，获准的业务动作由后端独立校验并执行；默认 Mock，无需外部模型账户，也可显式连接自己的 DeepSeek 账户。

该原型仅绑定本机回环地址，用于学习和演示。交接为文件演示，最终业务判断由人工记录。请使用合成资料。

## 运行测试

在仓库根目录安装 Python 依赖后运行：

```powershell
Push-Location workspaces/live_owner_test_v1
..\..\.venv\Scripts\python.exe -m pytest -q
Pop-Location
```

## 许可证

[MIT](LICENSE)
