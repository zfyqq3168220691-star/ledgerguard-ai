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

首次运行会通过业务 API 生成合成记录。后续运行会沿用本次克隆的本地数据，数据文件保存在 `outputs/` 下。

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
- **证据核对** 根据岗位及授权范围提供本地只读查询。公开版使用调查回放及本地查询，启动时无需外部模型账户。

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
