# AgentHub 使用指南

## 新项目和切换

- 点「新建项目」，输入名称和保存位置，选择「创建并切换」。程序新建同名子目录，初始化本机 Git，写入 README.md 并完成首次提交。不需要 GitHub，也不用提前建文件。不会覆盖同名路径。
- 「切换项目」直接选已有项目根目录。已有提交的仓库不要求 README。对没有 Git 记录的文件夹，确认后自动初始化。已有文件的目录只建立空基线，不会自动提交你的文件或暂存区。要让 Codex 使用其中的内容，请先在 Git 提交需要共享的文件。
- 切换后检查桌面的项目名称和连接状态。所有使用此连接的网页对话共享一个当前项目。最好换新对话，或让已有对话先调用 project_status 核对项目再派工。不会搬迁历史任务或将旧项目的补丁套用到新项目。运行中的任务结束后可以切换。

## 查看协作记录

- 双击任务，或者选中任务点「协作记录」。顶部下拉可切换当前项目全部批次。A、B、C 按派工顺序区分，即使角色同名也会分开。记录会自动刷新，查看不会暂停后续派工。
- 各 Agent 页显示指令、模型设置、预定文件、公开进度、回复和错误。CLI 没有发送中间消息时只会显示状态。输出文件页可查看每个 Agent 已返回的内容、累计候选文件和 Git 补丁，受阻批次的累计候选可能来自上轮。
- 「审查与返工」显示接续关系、网页端发给插件的 review_note、返工目标和交付说明。不会读取网页对话中的其他内容。旧任务只展示已有的派工、报告和文件，无法补录未保存的会话。
- 默认开启「保留 Codex 会话」。本机 Codex 也会保存包含输入文件快照的会话。需要限制额外留存时可取消勾选，对后续启动的批次生效，不删除旧记录。此时 AgentHub 仍保留协作记录。请只在可信电脑上使用。
- 新任务在收到会话 ID 后可以点「在 Codex 打开」。若客户端未显示该 CLI 会话，可用「复制续聊命令」在终端续聊。建议等任务结束后再追问，手动追问可能消耗额度，结果不会自动回写或触发交付。

## 手动调整模型

在桌面主窗口选择「Codex 模型」和「推理强度」。勾选「允许提高强度」时，所选档位是最低要求。取消勾选会锁定档位。初始选择为 GPT-6.3 Astra、极高（xhigh），允许提高到最高（max）。所有项目共用本机设置，修改立即保存到 state/dispatch.json。已排队和已运行的任务沿用各自入队时的参数，新的返工批次按当前设置执行。

- 下拉列表参考本机 Codex 模型目录，列出常规推理档位。Ultra 和 Persistent 涉及额外的调度行为，本工具不开放这两种模式。模型可用性仍取决于账号。选择会影响用量和用时，不更改网页端 ChatGPT 的模型或全局 Codex 设置。
- 网页端读取 project_status.model_policy，默认省略派工字段即可。submit_plan 的 plan 或 tasks 内可选 model 与 reasoning_effort，前者必须与桌面相同，后者须在 allowed_efforts 之内，子任务指定值优先。若插件缓存旧版字段，直接省略即可。使用新 request_id 才会按新设置派工。
- submit_plan 和 job_result 的 worker_settings、任务详情及报告显示请求参数。旧版未记录的历史任务不推测模型。参数表示发给 Codex 的要求，不作为服务端实际路由的证明。模型请求失败不会自动换模型。

## 运行流程与权限

- 网页端通过 OpenAI 隧道调用本机 MCP 服务 → SQLite 排队 → 桌面自动启动 Codex CLI → 本机生成候选补丁并做静态检查 → 网页端主动查询报告和补丁 → 自行返工或提交交付说明 → 本机生成独立成品目录。网页端无法由本机主动唤醒。
- 只绑定你授权用于自动开发的仓库和可信的个人工作区。连接方可以查询历史，选择已提交的文件交给 Codex，发起会消耗额度的任务和要求导出成品。程序拦截常见密钥路径，但无法识别所有敏感内容。不要绑定含有机密材料的仓库。未提交的修改不会被读入成品。
- 隧道使用独立的 Platform 运行密钥建立出站连接。建议给专用密钥只开 Tunnels Read 和 Use。桌面版仅在验证成功后按隧道 ID 保存为本机当前 Windows 用户的通用凭据。同一用户下运行的程序可能访问该凭据，请只在自己的可信电脑上使用。「忘记密钥」断开并删除本机副本，不会撤销平台密钥。更换密钥可以先忘记旧密钥，再输入新的。
- 保持连接、查询任务和打包不会启动本机 Codex 开发任务。每批开发或返工自动启动 1 至 3 个 Codex 任务，共享当前账户用量。执行前会核对 ChatGPT 登录状态，排除常用 API 密钥环境变量，无法确认则停止。超出套餐的积分或按量费用取决于账户设置。隧道密钥不用于发起模型推理。官方公开 API 价格页未列出独立的隧道价格，不能据此保证账单为零。
- [隧道说明](https://developers.openai.com/api/docs/guides/secure-mcp-tunnels) · [Codex 计费](https://learn.chatgpt.com/docs/pricing) · [API 定价](https://developers.openai.com/api/docs/pricing) · [Platform 用量](https://platform.openai.com/usage)

## 插件首次配置（已经安装可跳过）

1. 在 [OpenAI Platform 隧道](https://platform.openai.com/settings/organization/tunnels) 创建专用于 AgentHub 的隧道，关联你的个人 ChatGPT 工作区。新建需要 Tunnels Read + Manage，运行和选择隧道需要 Read + Use。使用 [Platform 运行密钥](https://platform.openai.com/settings/organization/api-keys)。[官方连接说明](https://developers.openai.com/api/docs/guides/secure-mcp-tunnels)
2. 将官方 Windows 客户端放在 `tunnel/tunnel-client.exe`，打开 `AgentHub.cmd`，首次弹窗填写隧道 ID。随后在桌面连接框输入运行密钥，等提示隧道已连接后保持托盘程序运行。
3. 在 [ChatGPT 插件](https://chatgpt.com/plugins) 中点 **添加 → 添加自定义 MCP 服务器 → 隧道**。填入名称 AgentHub 和同一个隧道 ID。此版本只适合你本人专用的隧道，MCP 服务本身没有第二层登录，身份验证选“无需身份验证”。有权调用该连接的人可查看绑定项目名、任务目标、报告和补丁，并直接提交可自动执行的任务。请核对权限和网页提示，创建并安装插件。
4. 在支持插件的聊天里选中 @AgentHub，先询问当前模式和项目名。以 project_status 返回的 mode 和 workflow 为准。

### 网页提示“应用配置受到速率限制”时

先看本机窗口。隧道进程在运行和本机 ready 状态都只能说明本机服务已启动。客户端要成功从 OpenAI 轮询至少一次，才能确认连接。

- **401** 表示 OpenAI 拒绝了认证。请核对所属组织并重新输入完整原始运行密钥。若已丢失原文，在同一组织创建一把 Restricted 运行密钥，Tunnels 权限选 Read 和 Use。
- **403** 请核对密钥权限及所属组织中账号的 Tunnels Read 和 Use 授权。
- **429** 表示本机隧道请求也受到限流，稍后再启动。若本机显示已连接而网页仍限流，保留隧道进程，稍后重试创建。

参考 [隧道权限说明](https://github.com/openai/tunnel-client/blob/master/docs/permissions.md) 和 [客户端故障排查](https://github.com/openai/tunnel-client/blob/master/docs/troubleshooting.md)。

## 网页端工具协议

1. project_status 核对当前仓库、基线提交和最近 15 批状态。submit_plan 登记开发任务。重试使用相同 request_id 和参数，修改计划使用新编号。每批并行 1 至 3 个任务，指定 files 和互斥的 outputs。inspect 仅读，tests 可以编写测试。include_tree 允许提供最多 500 个文件名。省略 review。
2. queued 与 running 分别为排队和执行。用 job_result 等待并轮询，每次最多 30 秒，补丁按 offset 分页。旧版 pending 不会自动重放。
3. review 表示等待网页端检查。若为 blocked，先排查原因。使用 parent 指向上批并更换 request_id 可继承上轮文件和报告。上批报告最多继承 12000 字符。每个输入文件最多 100 KB，合计 160 KB，普通 UTF-8 文本。
4. 审查通过后，把 job_result 返回的 delivery_plan 中 tasks[0].instruction 替换成真实交付说明、入口和测试范围，原样保留其余字段，调用 submit_plan。该请求绑定本轮基线、报告、补丁，不会启动新模型。打包过程中为 publishing，完成后为 delivered。重复交付不会覆盖已生成的成品。
5. 成品位于 state 下对应的项目和任务目录内。开发任务按 Git 基线复制普通文件并叠加全部候选改动。跳过常见敏感文件、子模块和符号链接，基线快照上限 1 GiB 或 5 万个文件。只读分析交付 Markdown 报告。不会自动运行项目代码、安装依赖、发布或合并。Git 补丁检查与 Python、JSON、JS 语法检查不能替代实际运行验证，网页端应如实说明缺口。

## 切换项目及本机使用

桌面版可以直接点「切换项目」。若使用命令行，请先从托盘退出桌面版，在此目录打开 PowerShell。绑定的目录必须是有提交的 Git 仓库根目录。更换项目后重新启动，连接会展示新项目的历史结果。

```powershell
.\.venv\Scripts\python.exe hub.py bind 'D:\你的项目'
.\.venv\Scripts\python.exe hub.py status
```

恢复演示可使用 `bind .\demo`。使用 `hub.py result <编号>` 查询指定任务，使用 `hub.py export <编号>` 重新导出报告及补丁。项目状态与任务记录留在本机，运行目录不纳入版本控制。
