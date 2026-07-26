# Windows 便携版

## 用户入口

正式发布文件为：

- `release/T-T-Agent-Windows-x64.zip`
- `release/SHA256SUMS.txt`
- `release/T-T-Agent-Windows-x64.verification.json`

当前 2026-07-18 发布包大小约 25.7 MiB，SHA-256 为
`CB2A60A3B9473C605DD6E0A9300B01DB8C5D329F83EEC32C7A13477E1DB98A17`。

解压 ZIP 后双击 `Start-T-T-Agent.cmd`。程序不会覆盖原论文，项目输出由用户自行选择目录。
DOCX 检查和修改无需安装编辑器；转换 PDF 可使用本机 Microsoft Word 或 WPS Writer。
应用设置、最近项目元数据、DPAPI 密钥库和私有规则保存在当前用户的
`%LOCALAPPDATA%\T-T Agent\`，不写入解压目录；论文与项目产物仍只写入用户选择的位置。

正式入口使用 React + WebView2，并通过原生文件对话框选择论文、规范和项目目录。旧 Tk
兼容入口仍保留“活动文档”桥接；活动文档必须已经保存为本地 `.docx`，Agent 只取得路径和
保存状态，不保存、关闭或改写编辑器中的原文。

## 环境检查

冻结自检会验证运行时、DOCX/PDF 依赖、pywebview、React 构建资源、Tk 兼容界面和项目目录写入能力，
并报告 Word 与 WPS 的本机注册状态。Word/WPS 均未安装不会阻止 DOCX 核心流程，
但不能执行本地 PDF 导出；自动模式会按 Word、WPS 顺序尝试可用提供方。

发布目录中的 `doctor-build.json`、`catalog-build.json` 和 `capabilities-build.json` 是构建机
冻结环境证据。能力检查覆盖本地自然语言路由、项目内格式问题对话回答、哈希绑定模型预览、
Agent 工具白名单、DPAPI、React 首页、回环健康检查和随机令牌 RPC。正式构建还会从 ZIP 解压
副本再次执行三类自检并比较
EXE SHA-256，结果写入 `T-T-Agent-Windows-x64.verification.json`，避免只验证构建目录。

当前正式包的能力检查仍为 11/11。源码已新增
`local_research_attachment_import_without_network`，下一次重构建应达到 12/12，并从 ZIP
独立解压副本复验；在此之前，研究附件对话导入和语言任务术语表预填不视为正式发布能力。

## 可复现构建

先安装项目的 `package` 依赖，再在 Windows 本机 PowerShell 中执行：

```powershell
python -m pip install -e ".[package]"
powershell -NoProfile -ExecutionPolicy Bypass `
  -File scripts\build_windows_portable.ps1 -Clean
```

脚本依次完成 PyInstaller `onedir` 构建、冻结 EXE 三类自检、用户说明复制、ZIP 压缩、解压副本
复验和 SHA256 生成。任何必需检查失败都会中止发布。

## 当前边界

- 当前发布目标为 Windows x64，尚未做代码签名，首次运行可能出现系统信誉提示。
- Windows 需要 Microsoft Edge WebView2 Runtime；现代 Windows 通常已安装，冻结自检仍必须验证。
- WPS 已纳入环境识别，但编辑器内侧边栏尚未实现；独立 WebView2 工作区仍是正式入口。
- Word/WPS 已支持活动文档路径桥接和指定编辑器打开结果，但仍不会原位覆盖活动文档。
- 论文内容默认仅在本地处理；外部模型请求必须另行生成、逐次批准后才能发送。
- 2026-07-18 对话 Agent 迭代与当前包边界见
  `docs/archive/2026-07-18-conversation-agent-iteration.md`。
