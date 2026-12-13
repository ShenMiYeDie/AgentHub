# AgentHub
全程走订阅套餐费用，嫌麻烦直接把该项目地址贴给ai帮忙部署
在网页版 ChatGPT 里描述目标，由 Windows 上的 AgentHub 把任务分给本机 Codex CLI。每批最多并行处理三个子任务。ChatGPT 可以读取补丁、提出返工要求，最后把通过审查的版本导出到独立目录。

**Windows · Python 3.13 · FastMCP · PySide6 · SQLite · Git**

![AgentHub 协作记录，展示单词计数示例中各个 Agent 的指令和回复](docs/example.png)

上图来自下方的离线示例。三个模拟 Worker 分别负责核心函数、命令行入口和测试文件。

## 快速体验

准备 Windows、Git 和带有 `py` 启动器的 Python 3.13。在 PowerShell 中运行以下命令。

```powershell
git clone https://github.com/ShenMiYeDie/AgentHub.git
cd AgentHub
.\Setup.cmd
.\.venv\Scripts\python.exe -X utf8 example.py
```

安装脚本会建立虚拟环境、安装依赖，并准备独立的示例 Git 仓库。示例不需要登录、密钥或隧道。它在临时目录中提交同一个请求两次，验证只创建一批任务，再生成补丁、检查语法并打包。退出时临时文件会自动清理。

## 从需求到交付

| 环节 | 设计 |
| --- | --- |
| 派工 | `project_status` 返回绑定项目、提交号和模型设置。`submit_plan` 按请求 ID 去重，拒绝重叠的输出路径。 |
| 执行 | 线程池并行启动一至三个 Codex CLI 进程。所有角色共享指定的 Git 文件快照，各自返回结构化候选文件。 |
| 记录 | SQLite 保存任务和事件，桌面按角色展示公开消息、回复、输出文件及错误。 |
| 审查 | `job_result` 返回报告和分页补丁。返工通过 `parent` 继承上一批修改，`review_note` 记录审查依据。 |
| 交付 | 用临时 Git 索引检查补丁。在独立目录生成基线与候选修改的合成快照，原仓库保持不变。 |

## 连接网页版 ChatGPT

1. 安装 Codex CLI 或包含 CLI 的 Codex 桌面版。使用 ChatGPT 登录，并通过 `codex login status` 检查登录方式。
2. 按照 [OpenAI 隧道指南](https://developers.openai.com/api/docs/guides/secure-mcp-tunnels) 配置个人专用隧道。将 [官方 Windows 客户端](https://github.com/openai/tunnel-client/releases) 放在 `tunnel/tunnel-client.exe`。本项目不分发第三方可执行文件。
3. 打开 `AgentHub.cmd`，填入隧道 ID 和运行密钥，选择有权共享的本机项目。在 ChatGPT 创建指向同一隧道的自定义 MCP 连接。具体步骤见[使用指南](docs/guide.md)。
4. 先让 ChatGPT 查询项目名称，再提交一个小任务。桌面端可调整模型、推理强度及会话留存策略。

> **使用边界**　此工具适合个人可信工作区。连接可自动派工并消耗 Codex 额度，服务端没有额外的用户鉴权层。请勿公开暴露服务或绑定含机密数据的项目。任务记录、交付快照及原生会话可能包含代码。密钥由 Windows 凭据管理器保存，请勿提交到 Git。

ChatGPT 需要主动查询任务结果，桌面端无法唤醒已停止的网页对话。补丁检查和语法检查不代表项目测试通过。交付前仍需按项目要求做实际验证。

## 开发与测试

```powershell
.\.venv\Scripts\python.exe -X utf8 -m unittest discover -v
```

测试用临时仓库和模拟回复检查重复请求、模型限制、断线重连、并行记录、返工继承与交付隔离。凭据测试使用随机测试条目，结束后清理。

| 源码 | 职责 |
| --- | --- |
| [hub.py](hub.py) · [workers.py](workers.py) | MCP 工具、任务状态机、Codex 进程、Git 补丁 |
| [desktop.py](desktop.py) · [history.py](history.py) | 桌面界面与协作记录 |
| [session.py](session.py) · [connect.py](connect.py) | Windows 凭据、隧道连接和重试 |
| [projects.py](projects.py) · [delivery.py](delivery.py) | 项目初始化与独立快照交付 |

项目由作者设计协作流程，使用 Codex 辅助开发。
