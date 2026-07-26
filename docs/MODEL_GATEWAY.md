# 模型与权限网关

## 原则

模型外发默认关闭。离线规则和本地意图路由器先处理确定任务，只有用户主动准备并批准具体请求，
或已配置模型且本地无法理解自由表达时，才创建外发预览。配置密钥不等于同意发送任何内容。

当前数据范围彼此独立，授权不能继承：

- `requirements_only`：格式要求文件提取文本；
- `selected_evidence_excerpts_only`：用户选中的本地证据片段；
- `selected_paragraphs_only`：用户选中的论文段落；
- `conversation_text_attachment_names_workspace_metadata`：对话文字、附件名和最小工作区状态。

## 四步流程

1. `prepare`：提取待发送数据，生成本地输入文件、完整预览、来源哈希和请求记录，不联网。
2. `status`：查看提供商、端点、模型、完整输入文件、字符数和 SHA-256。
3. `approve`：把一次授权绑定到 `input.txt` 的确切哈希。
4. `run`：再次计算哈希，一致才调用模型；调用后该授权不能复用。

对话规划器还有第 5 步：模型只能提出白名单工具，用户再次确认后 Python 才执行；模型结果本身
不能批准查询、修改 DOCX 或越过阶段复核。新消息会使尚未执行的旧对话请求失效。

任何内容变化都会进入 `approval_invalidated`。模型调用失败进入 `failed`，需要重新准备和
授权，不会悄悄重试或切换提供商。

## API Key

密钥只从允许的环境变量或 Windows 当前用户 DPAPI 加密库读取。请求记录、会话、错误信息、
设置和 RPC 响应都不保存或返回明文。OpenAI 提供商固定使用官方 HTTPS Responses 端点和
`OPENAI_API_KEY`。用户配置的 Responses 兼容端点只能使用独立 `COMPATIBLE_API_KEY`，防止
把 OpenAI 密钥发送给第三方。兼容端点必须显式提供 URL；非本机地址禁止使用明文 HTTP。

“OpenAI-compatible”并不自动表示支持本项目使用的 Responses 严格结构化输出；端点必须实现
`/v1/responses` 以及 `text.format` JSON Schema 契约，普通 Chat Completions 地址不能直接填写。

## 模型输出边界

模型只能返回对应数据范围的结构化建议或工具提案，不能直接调用 DOCX 修复器。网关同时执行：

- 严格 JSON Schema 输出约束
- 本地二次 Schema 校验
- 允许角色、字段和 Agent 工具白名单
- 置信度范围校验
- 格式证据摘录必须逐字存在于输入
- 综述论断只能引用已批准证据 ID
- 语言候选必须精确唯一定位于所选段落
- 对话工具必须与当前工作区类型匹配并再次确认

通过网关的结果仍是建议稿。格式、证据和语言结果继续进入人工复核；对话工具提案继续进入
用户确认和 Python 状态校验，不能仅凭模型输出改变文档或联网状态。

实现依据：

- OpenAI Responses API：<https://developers.openai.com/api/reference/resources/responses/methods/create>
- Structured Outputs：<https://developers.openai.com/api/docs/guides/structured-outputs>
