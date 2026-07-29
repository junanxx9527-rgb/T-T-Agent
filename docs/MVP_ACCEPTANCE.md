# 格式化 MVP 验收记录

## 结论

截至 2026-07-18，T-T Agent 已形成完整、可恢复、可审计的本地 DOCX 格式化 MVP。
代表性端到端项目状态为 `completed`，源文件哈希保持不变，最终审计问题数为 0，
最终 DOCX 与 PDF 均已生成并完成视觉复核。

## 闭环证据

| 验收项 | 结果 | 证据 |
| --- | --- | --- |
| 新建与恢复项目 | 通过 | `session.json` 可重载，项目 ID 一致 |
| 人工确认 | 通过 | 未确认前禁止执行，回答持久化 |
| 模板预览 | 通过 | 生成不含论文正文的 `template-preview.docx` |
| 分阶段修复 | 通过 | 51 个表格几何问题完成单阶段修复 |
| 源文件保护 | 通过 | 验收前后 SHA-256 一致 |
| 最终复检 | 通过 | `audit-final.json` 的问题数为 0 |
| PDF 输出 | 通过 | 本地 Word 与 WPS 均完成导出；WPS A4、1 页 PDF 渲染无裁切或重叠 |
| 本地隐私 | 通过 | 会话为 `local_only`，外部请求仍待独立审批 |
| 桌面工作流 | 通过 | 新建、待确认、已完成状态均完成真实截图验收 |
| 最小视口 | 通过 | `940 x 700` 无按钮遮挡、文字溢出或主流程缺失 |
| 自动化回归 | 条件通过 | 依赖完整环境曾完成 263/263；2026-07-26 归档复测为 261/263，两个失败仅因当前 Python 缺少 `pywebview`，业务逻辑测试无失败 |
| Windows 便携版 | 通过 | 从最终 ZIP 解压后完成三类自检，冻结环境自检 9/9、能力检查 11/11 通过，EXE 哈希一致 |
| Word/WPS 活动文档桥接 | 条件通过 | 保存状态、格式与只读路径契约已自动验证；真实活动文档元数据读取等待用户授权 |

验收项目入口：`output/mvp-acceptance/`。
旧 Tk 截图入口：`output/desktop-ui-qa/`。React 工作区真实浏览器截图入口：`output/playwright/`。
Windows 发布入口：`release/T-T-Agent-Windows-x64.zip`。

## 已支持规则的准确性

十一个开发回归样例共包含 236 个显式标注问题，覆盖公式布局、图片、页眉页脚、
段落分页、学术结构、三线表、表格内容、表格几何和表格分页。当前重新生成结果为
236/236 检出、0 多报、0 漏报、修复后 0 残留，11/11 源文件完整性检查通过。

这个结果证明的是当前规则实现的确定性闭环，不等同于“所有学校和期刊模板的统计准确率”。
跨期刊 95%/99% 指标需要独立、标注完成且不参与开发的真实文档测试集；在该测试集建立前，
项目不宣称未经测量的泛化准确率。

稳定报告位于 `output/benchmarks/format-mvp-development-current/report.md`；
清单位于 `benchmarks/format-mvp-development.json`。

## 复现

```powershell
python scripts/verify_mvp.py `
  output/academic-table-geometry-demo/table-geometry-errors.docx `
  output/academic-table-geometry-demo/table-geometry-rules.json `
  output/mvp-acceptance `
  --memory-dir output/mvp-acceptance-memory `
  --pdf

python -m unittest discover -s tests
```

验收脚本会创建或恢复项目，检查源文件哈希、最终审计、DOCX、PDF、模板预览和项目重载，
并将机器可读结论写入 `output/mvp-acceptance/mvp-acceptance.json`。

## 2026-07-15 可用性加固

- 新项目拒绝非空目录，已存在文件保持原样；损坏规则不会留下半项目。
- 桌面结果入口按真实文件状态启用，文件丢失时提供可理解的恢复提示。
- 新增桌面端和 `agent retry-pdf` 命令行恢复路径，重导出只读取最终 DOCX。
- 真实 Word 重试后会话事件数从 6 增至 7，末项为 `pdf_export_retried`。
- 重试前后最终 DOCX 的 SHA-256 均为
  `D0FF7612D4C37BB5C1FA72CD585C3E3B11C596EA8CEE0AB27130F1C2CDC20C65`。
- 重导出的 PDF 为 A4、1 页、102758 字节；最终审计仍为 0。

## 2026-07-15 准确率基准

- 新增 `benchmark` 命令，输出机器可读 JSON 和人类可读 Markdown。
- 逐问题代码计算真阳性、多报和漏报，并按格式类别汇总精确率与召回率。
- 修复后重新检查残留，同时验证源 DOCX 哈希、输出可打开性和内容策略。
- 纯格式案例要求内容指纹完全一致；授权结构修改要求新编号出现且旧编号消失。
- `independent_holdout` 只接受真实 DOCX 与规则包路径，拒绝项目内 builder，防止将
  开发样例冒充独立测试集。
- 私有语料和私有清单路径已加入 `.gitignore`。

## 2026-07-29 真实留出集冻结协议

- 新增 `holdout init/add/remove/status/freeze/combine`，初始化不运行检测器。
- 文档地图不保存正文，只记录位置、样式、字符数、文本哈希和结构计数。
- 每个问题独立标注代码、类别、位置和 `fixed/manual` 预期。
- 冻结同时绑定源 DOCX、规则包与标注文件 SHA-256，任一变化在创建输出前失败。
- 独立留出按代码和位置共同计分；同代码错位置会同时计为假阳性和假阴性。
- 协议 v1 只允许不改变字符内容的 `preserve` 案例；结构文本变化尚未开放。

## 2026-07-15 Windows 便携版（2026-07-18 已重构建）

- 新增可复现的 `scripts/build_windows_portable.ps1 -Clean` 发布流水线。
- 发布物自带 Python、Tk、DOCX 与 PDF 规范解析依赖，不要求用户另装 Python。
- 当前最终目录约 58.3 MiB，ZIP 约 25.7 MiB；SHA256 写入 `release/SHA256SUMS.txt`。
- 当前冻结环境检查为 9 项通过、0 项提示、0 项失败，本机识别到 Word 与 WPS 注册信息。
- 最终 ZIP 已解压到独立目录重新自检，并真实启动首页与已完成项目界面。
- 视觉证据为 `portable-setup-final.png` 和 `portable-completed-final.png`。

## 2026-07-15 Word/WPS 活动文档桥接

- 桌面论文路径旁新增“活动文档”菜单，可选择 Microsoft Word 或 WPS Writer。
- 只读取 ProgID、本地路径、保存状态和只读状态，不调用保存、关闭或正文读取。
- 有未保存修改、无本地路径或不是 `.docx` 时拒绝接入。
- 新增 CLI `editor active --editor word|wps` 和 12 项桥接/控制器回归测试。
- 新增 CLI `editor open` 与桌面“在指定编辑器打开最终 DOCX”，从 32/64 位注册表白名单
  解析 Word/WPS 可执行文件，不通过 shell 拼接用户路径。
- 新版冻结 EXE 首页已完成视觉验收，证据为 `editor-bridge-portable-final.png`；
  当日旧版最终 ZIP 解压自检为 7/7 通过，当前版证据见文末 2026-07-18 记录。
- 因本机已有用户 Word/WPS 活动实例，未在没有明确授权时读取其 `ActiveDocument`；
  真实编辑器兼容性结论仍需专用测试文档或用户明确授权。

## 2026-07-15 期刊模板目录

- 新增 `templates list/search/show` 和桌面“模板”来源选择器。
- 首个条目为 IEEE Transactions on Quantum Engineering v4，只使用 IEEE Author Center
  官方模板索引与 TQE v4 PDF，并记录访问日期、别名、版本和适用刊物。
- `trans` 只是搜索别名，界面明确警告不得将 TQE 当作所有 Transactions 的通用模板。
- TQE 当前覆盖图题下置与阿拉伯编号、表题上置与大写罗马编号、公式右侧阿拉伯编号；
  双栏语义分节、标题作者区、摘要约束和参考文献等保持人工核对。
- 新增大写罗马表号的检查与授权修复；开发基准增至 11 案例、236 个标注问题。

- 便携构建会在冻结 EXE 中加载模板目录和规则包，并写出 `catalog-build.json`；缺少
  `ieee-tqe-v4` 或其部分覆盖规则时，构建直接失败。
- 模板选择器在 `760 x 500`、桌面首页在 `940 x 700` 完成截图复核。

## 2026-07-15 阶段复核检查点

- 保留 `agent run` 一键批处理，同时新增 `agent next-stage` 单阶段执行。
- 每个阶段完成确定性修复与复检后进入 `stage_review`，并在会话摘要中公开中间 DOCX 的
  输入、输出和剩余问题数；未显式复核时，批处理和下一阶段均拒绝继续。
- `agent review-stage --accept` 接受本阶段并进入下一阶段；`--reject` 恢复该阶段输入，
  保留被退回中间稿和用户备注作为审计事件。
- 接受时重新执行该类别审计，并记录中间稿生成/复核 SHA-256；若用户手改后重新引入阻断问题，
  接受失败并恢复阶段输入。每次重试使用独立文件名，不覆盖之前被退回的稿件。
- 每个批处理阶段和交互尝试都生成同名 `.audit.json`，记录输入/输出 SHA-256、文本 SHA-256、
  字符数、结构化内容指纹、修复/残留/新增问题和复核结论，不写入论文文本。
- 逐阶段接受完成后才生成最终 DOCX、最终审计与可选 PDF；全过程不覆盖源文件。

## 2026-07-15 私有规则复用

- 完成项目的确认规则按 `id@version#sha-prefix` 修订键写入本地私有目录，索引不含论文正文。
- 新增 `memory list/search/show`，新项目可通过 `agent start --memory-rule` 直接选择旧规则。
- 同 ID、同版本但内容不同的规则作为独立修订保留，避免静默覆盖历史规则。
- 复用前验证规则路径仍位于私有目录、文件存在、JSON 可加载且 SHA-256 与索引一致；任一项
  不满足就拒绝启动项目。

## 2026-07-16 Word/WPS PDF 导出

- 新增统一 `auto/word/wps` PDF 提供方；兼容旧 Word 入口，自动模式按 Word、WPS 顺序回退。
- 每次导出验证源 DOCX SHA-256 未变化、PDF 文件头、可解析页数和页面尺寸，并将成功或失败
  尝试写入 `final/pdf-export.json`。
- 使用独立、不可见的 `Kwps.Application` 实例打开项目内非私密测试 DOCX；未读取用户现有
  `ActiveDocument`。正式 CLI 与 Agent 会话重试均成功。
- 会话末项为 `pdf_export_retried`，请求和实际提供方均为 `wps`；最终 DOCX SHA-256 仍为
  `D0FF7612D4C37BB5C1FA72CD585C3E3B11C596EA8CEE0AB27130F1C2CDC20C65`。
- WPS 输出为 A4、1 页、67985 字节，PDF SHA-256 为
  `6F8AA535367919922D2720FFD1C671BB45599F82F57572C0612FB2C423CB3F65`；渲染复核无裁切、
  重叠或乱码。

## 2026-07-18 对话 Agent 与当前发布版

- 自然语言成为正式主入口：本地确定性路由可直接执行已知工作流，不确定意图可进入可选模型规划。
- 模型规划先展示精确外发内容并绑定哈希；模型只能提议白名单工具，实际执行仍需第二次明确确认。
- 当前 ZIP 的 SHA-256 为
  `CB2A60A3B9473C605DD6E0A9300B01DB8C5D329F83EEC32C7A13477E1DB98A17`。
- 发布流水线从 ZIP 解压副本复验冻结环境、模板目录和对话能力，并确认源/解压 EXE 哈希一致。
- 依赖完整环境的全量回归为 263 项通过；本机冻结自检同时识别到 Word 与 WPS，未读取用户
  活动文档。2026-07-26 使用缺少 `pywebview` 的复测 Python 得到 261/263，两个失败均为
  `tests/test_doctor.py` 的环境断言，不是业务逻辑回归。
- 单个 DOCX 搭配模糊指令时，TT 会纯本地询问格式或语言任务；用户自然语言回答后任务卡自动
  展开并保留原附件。真实浏览器已在 1280 x 820 和 480 x 760 验收，控制台 0 错误、0 警告。
- 当前 ZIP 的独立解压版已真实启动，EXE 哈希为
  `67DB30DEE2BA108002B4A5FDC450E89CE19DC5B1646FF10E07874A2FB01BDE1C`，并仅在
  `127.0.0.1` 建立一个随机端口监听；验收后进程和临时目录均已清理。
- 格式工作区可直接用自然语言回答确认、冲突选项和数值问题，阶段接受/退回备注也可通过对话
  完成；研究批准与真正执行仍是两个明确命令；语言候选只逐项决定，跨 run 项不能自动接受。
- 真实 React 页面输入“允许”后，项目时间线、下一问题和本地对话同步更新；证据为
  `output/playwright/format-chat-answer-1280x820.png`，控制台 0 错误、0 警告。
- 冻结能力检查增至 11/11，其中 `stateful_format_answer_without_network` 会在临时项目中
  真实创建 DOCX 格式会话、通过对话回答问题并验证未联网；构建目录与 ZIP 解压副本均通过。
- 当前源码另已加入研究附件显式导入和语言术语表预填，并将下一版冻结能力门禁扩展为 12 项；
  这两项尚未进入当前 ZIP，发布边界见
  `docs/archive/2026-07-18-conversation-agent-iteration.md`。
