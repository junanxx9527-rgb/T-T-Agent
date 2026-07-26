# Agent 前端产品研究与决策

## 研究结论

T-T Agent 不是通用聊天机器人，也不是传统“表单套壳”。它的主界面需要同时承载：

- 持久任务与恢复入口；
- Agent 时间线、确认问题和阶段状态；
- DOCX、PDF、审计、检索结果和证据片段；
- 查询、全文片段和模型调用的逐次授权；
- Word/WPS、模型、兼容接口和 API 密钥设置。

因此正式界面采用安静、密集但可扫描的学术工作台，不采用营销首页、装饰性大卡片、
高饱和撞色或为了“有设计感”而加入的纹理和渐变。

## 参考产品

### Hermes

用户所指 Hermes 尚待确认；当前研究对象暂按 Nous Research Hermes Desktop 处理，最终品牌
不能在用户确认前照搬。

- Hermes 官方架构把 Python Agent 核心与 Electron/React 桌面界面分开，通过 JSON-RPC
  连接；桌面拥有独立的会话、输入、审批和命令表面：
  <https://github.com/NousResearch/hermes-agent/blob/main/AGENTS.md>
- Hermes Dashboard 把会话、设置、API 密钥、日志、技能和状态分成独立信息面，同时默认只
  绑定 localhost：
  <https://github.com/NousResearch/hermes-agent/blob/main/website/docs/user-guide/features/web-dashboard.md>
- Hermes Desktop 的近期发布强调会话搜索、模型选择、任务状态、错误提示、简体中文和窗口
  化子任务，而不是单纯换色：
  <https://github.com/NousResearch/hermes-agent/releases>

T-T Agent 借鉴的是“核心与界面分层、会话恢复、任务时间线、审批可见、设置独立”这些产品
结构，不复制 Hermes 的 Electron 体积、通用终端能力或品牌外观。

### 前端 Skill

已安装 Microsoft `frontend-design-review` skill，并将它用于任务路径、单一主操作、错误透明、
键盘可达和多视口检查：
<https://github.com/microsoft/skills/blob/main/.github/skills/frontend-design-review/SKILL.md>

未照搬该 skill 中不适合本项目的渐变、纹理、夸张构图建议。Anthropic 的
`frontend-design` 仅作为反模板化参考：
<https://github.com/anthropics/skills/blob/main/skills/frontend-design/SKILL.md>

## 技术决策

```text
React 工作区
    -> localhost JSON-RPC（随机启动令牌、无 CORS）
    -> WorkspaceService allowlist
    -> 格式 / 研究 / 阅读 / 综述 / 语言 Manager
    -> session.json 等现有持久状态

Windows 窗口
    -> pywebview / Edge WebView2
    -> 仅暴露文件对话框、文件夹对话框和受限产物打开
```

选择 pywebview 而不是 Electron，是为了复用 Windows 自带 WebView2、保持便携包尺寸可控，
同时获得 React 所需的布局和交互能力。pywebview 官方说明 Windows 最新 Chromium 渲染依赖
WebView2 Runtime，并支持 `js_api` 与原生文件对话框：
<https://pywebview.idepy.com/en/guide/installation>、
<https://pywebview.idepy.com/en/guide/api>。

## 信息架构

- 左侧窄栏：新建、工作区、设置。
- 任务栏：最近任务、类型、状态和搜索。
- 主区：格式时间线、研究证据或语言候选，始终只有一个主要下一步。
- 右侧检查器：项目路径、DOCX/PDF/审计/报告产物和隐私边界。
- 设置：主题、Word/WPS、PDF 提供方、模型、兼容接口、加密 API 密钥和权限说明。

格式、研究与语言不是三个互相复制的应用；它们共享同一任务壳、错误处理、设置、凭据和本地
项目索引。索引只存标题、路径、类型、状态、会话 ID 和时间，不存论文或证据正文。

## 凭据与权限

API 密钥来自环境变量或 Windows 当前用户 DPAPI 加密库，接口只返回是否配置和来源。
Microsoft 文档说明 `CryptProtectData` 通常把密文绑定到相同登录用户与计算机，
`CryptUnprotectData` 同时执行完整性检查；输出内存必须使用 `LocalFree` 释放：
<https://learn.microsoft.com/en-us/windows/win32/api/dpapi/nf-dpapi-cryptprotectdata>、
<https://learn.microsoft.com/en-us/windows/win32/api/dpapi/nf-dpapi-cryptunprotectdata>。

配置密钥不授予任何论文上传权限。研究查询、证据片段综述和段落模型检查仍分别执行
`prepare -> approve -> run`，并校验既有哈希。

## 已验证界面

Playwright 真实浏览器验收位于 `output/playwright/`，包括：

- `workspace-empty-fixed-1280x820.png`
- `new-format-1280x820.png`
- `format-question-1280x820.png`
- `format-restored-fixed-760x760.png`
- `format-restored-480x760.png`
- `settings-api-1280x820.png`
- `research-evidence-1280x820.png`
- `language-model-selection-1280x820.png`

已修复无检查器时的空列、窄视口网格覆盖、隐藏任务栏残留、刷新后任务恢复和移动设置入口。
最终 TT 视觉系统仍等待名称真实含义与 Hermes 具体对象确认。
