T-T Agent Windows 便携版

1. 双击 Start-T-T-Agent.cmd 或 T-T-Agent.exe 启动。
2. 论文、规范和项目文件只保存在用户选择的本地目录中。
3. DOCX 检查与修改不依赖编辑器；本地转换 PDF 可使用 Microsoft Word 或 WPS Writer。
4. doctor-build.json 是构建时的冻结运行时与 Word/WPS 能力检查记录。
5. 正式界面是 React + Windows WebView2 本地工作区；可独立于 WPS 运行，编辑器侧边栏属于后续版本。
6. 程序不会覆盖原论文。修改结果、审计报告和 PDF 会写入 Agent 项目目录。
7. “活动文档”菜单可以接入已保存的 Word/WPS DOCX；它只读取本地路径，不会保存或关闭编辑器中的文档。
8. 处理完成后，可从“打开”菜单明确选择用 Microsoft Word 或 WPS Writer 查看最终 DOCX。
9. “模板”来源可搜索本地期刊模板目录；部分覆盖模板会明确列出尚未自动处理的要求。
10. catalog-build.json 是打包时生成的模板目录自检报告；passed 应为 true。
11. 文献研究、全文证据、语言候选和模型请求都在同一工作区；任何联网执行仍需逐次批准。
12. API 密钥来自环境变量或 Windows 当前用户 DPAPI 加密库，界面不会回显已保存明文。
13. 自然语言对话默认在本地路由；API 模型理解必须先核对精确用户数据并逐次批准，模型提出的工具仍需再次确认。
14. capabilities-build.json 验证对话规划器、工具白名单、DPAPI、React 资源和随机令牌 RPC 均在冻结版本中可用。
