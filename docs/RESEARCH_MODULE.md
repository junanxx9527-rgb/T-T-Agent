# 文献研究模块

## 当前定位

研究模块是一个本地持久化、逐次授权的文献元数据检索工作流。它用于把选题转换为明确查询，
在用户检查并批准后访问公开学术数据源，再将返回的题名、作者、年份、DOI、摘要等元数据去重、
排序并生成本地报告。它不会把本地 DOCX、PDF、RIS 内容或论文全文附加到检索请求中。

当前实现是“文献发现”能力，不是全文精读或证据化综述。报告中的标题、摘要和引文数必须回到
原文核对，不能据此直接生成学术结论。

## 数据源

| 提供方 | 当前能力 | 凭证 | 官方资料 |
| --- | --- | --- | --- |
| Crossref | 题名、作者、出版物、DOI、摘要（若有）、引文计数 | 无需注册；可用 `TT_AGENT_CONTACT_EMAIL` 进入 polite pool | <https://support.crossref.org/hc/en-us/articles/214320426-REST-API> |
| Semantic Scholar | 论文元数据、摘要、引文计数、开放 PDF 链接（若有） | `SEMANTIC_SCHOLAR_API_KEY` 可选 | <https://www.semanticscholar.org/product/api> |
| OpenAlex | 论文元数据、倒排摘要、来源、开放获取信息 | 当前 API 要求 `OPENALEX_API_KEY` | <https://developers.openalex.org/guides/authentication> |
| PubMed | 生物医学题名、作者、期刊、日期、DOI | `NCBI_API_KEY` 与 `TT_AGENT_CONTACT_EMAIL` 可选 | <https://www.ncbi.nlm.nih.gov/books/NBK25497/> |

公开接口的授权、速率和字段可能变化，提供方失败会被逐项写入会话。只要至少一个提供方成功，
工作流仍会保留可用结果并进入 `completed_with_warnings`；所有请求均失败且没有本地结果时才失败。

## 国内数据库边界

当前没有接入可确认授权范围的知网、万方自动检索接口，也不抓取网页、不复用浏览器登录态、
不绕过验证码或下载限制。用户可在有权访问的平台中自行检索并导出 RIS，然后在本地导入：

```powershell
python -m tt_agent research import-ris cnki-export.ris `
  --project output/my-research `
  --source-label CNKI-export
```

RIS 文件仅在本机解析；其字节 SHA-256、来源标签和本地路径写入会话审计，内容不会发送给任何
提供方。中文 RIS 支持 UTF-8、UTF-8 BOM 和 GB18030。

## 授权工作流

创建研究项目只生成本地预览，不联网：

```powershell
python -m tt_agent research start "量子纠错中的神经网络译码" `
  --project output/my-research `
  --provider crossref `
  --provider semantic-scholar `
  --provider pubmed `
  --limit 20
```

随后检查 `query-preview.json`。它明确列出将发送的查询、提供方、条数、出站字段和排除字段。
批准同时绑定查询配置 SHA-256 和预览文件 SHA-256：

```powershell
python -m tt_agent research status --project output/my-research
python -m tt_agent research approve --project output/my-research
python -m tt_agent research run --project output/my-research
```

批准只允许执行一次。批准后修改查询、提供方、条数、数据范围或预览文件会在联网前使批准失效。
API 密钥只从环境变量读取，不写入 `research-session.json`、报告或检索结果。

## 本地成果

每个研究项目包含：

- `query-preview.json`：真正发送前的精确查询预览。
- `research-session.json`：批准、尝试、错误、导入和结果路径审计。
- `results.json`：去重、合并来源并排序后的结构化元数据。
- `report.md`：可阅读的本地检索报告和结论边界。

结果优先按规范化 DOI 去重；缺少 DOI 时使用规范化后的精确标题。合并时保留全部数据源、作者、
关键词和外部标识，摘要取信息较完整者，引文计数取较大值。当前相关性评分是透明的本地词项
匹配与小幅引文信号，不是模型判断，也不能代替人工筛选。

## 本地全文与证据候选

用户可把有权访问的 PDF、DOCX 或 EPUB 显式加入研究项目。该动作只读取本地文件，不执行网络请求，
也不修改源文件：

```powershell
python -m tt_agent research add-document paper.pdf `
  --project output/my-research `
  --work-id doi:10.1000/example

python -m tt_agent research add-document methods.epub `
  --project output/my-research

python -m tt_agent research reading-status --project output/my-research
python -m tt_agent research search-evidence "该方法如何提高逻辑保真度" `
  --project output/my-research `
  --limit 12
```

阅读库位于 `reading/`。`library.json` 保存来源路径、来源 SHA-256、块文件 SHA-256、页数、
字符数和提取警告；实际提取文本保存在项目内的 `documents/<document-id>/chunks.json`，属于
论文内容，应按私有学术材料保护。每个片段有稳定证据 ID、PDF 页码、DOCX 段落/表格行或
EPUB 书脊顺序与内部文件定位，以及
独立文本 SHA-256。块文件被移动、越出项目或篡改时，检索会在读取证据前拒绝。

`search-evidence` 使用本地 BM25 风格词项检索，不调用模型、不联网。结果写入
`reading/evidence/<request-id>/candidates.json` 和 `report.md`。它只是在全文中寻找值得人工
检查的片段，不会把相关性分数解释为学术论断已经成立。

PDF 目前通过 `pypdf` 提取文本并保留 1 起始页码。扫描页没有文字层时会拒绝静默导入；部分
页面为空时会写入警告。图片、公式、复杂表格和版面语义不保证完整，关键证据必须对照渲染页。
DOCX 当前提取正文段落和表格行；页码、绘图、脚注、修订和公式布局仍需打开原文核对。
EPUB 按容器、OPF manifest 和 spine 顺序离线提取 XHTML/HTML；加密或 DRM 保护的阅读内容
会被拒绝且不会尝试绕过。EPUB 定位不是稳定的纸书页码，图片、公式、表格、脚注与 CSS 布局
仍需在原阅读器中核对；需要精确页码引用时优先使用对应的可搜索 PDF 版本。

## 证据约束的模型综述

模型综述使用独立于文献检索的二次授权。准备命令只在本地选择最多若干候选片段并写出
`input.json`，不会调用模型：

```powershell
python -m tt_agent research synthesis-prepare `
  --project output/my-research `
  --evidence EVIDENCE_SEARCH_ID `
  --provider openai `
  --model YOUR_MODEL_ID `
  --max-evidence 8
```

用户应先检查命令返回的 `input_file`。文件精确列出问题、证据 ID、文献标题、来源哈希、位置、
片段文字和片段哈希；不含本地源文件路径，也不会默认包含全文。一次性批准同时绑定：

- `input.json` 内容 SHA-256；
- 候选证据文件 SHA-256；
- 提供方、端点、模型、数据范围、问题和证据集合的配置 SHA-256。

```powershell
python -m tt_agent research synthesis-status `
  --project output/my-research --request REQUEST_ID
python -m tt_agent research synthesis-approve `
  --project output/my-research --request REQUEST_ID
python -m tt_agent research synthesis-run `
  --project output/my-research --request REQUEST_ID
```

批准后修改片段、候选文件、模型或端点都会在联网前使批准失效。API 密钥只从环境变量读取，
不落盘；OpenAI 请求固定 `store: false`。本地 Responses-compatible 端点可用明文 HTTP，远程
端点必须使用 HTTPS。

模型必须返回结构化概览、逐条论断、证据 ID、置信度、限制、分歧和证据缺口；未知证据 ID 会
使请求失败。成功结果仍停在 `completed_pending_review`，不能直接视为结论：

```powershell
python -m tt_agent research synthesis-review `
  --project output/my-research --request REQUEST_ID `
  --accept --note "已逐条对照原文"
```

人工也可 `--reject`。系统记录模型原始草稿与复核稿 SHA-256，以及用户是否修改过草稿。即便
证据 ID 全部有效，也只能证明引用来源存在，不能自动证明模型解释正确。

## 后续核心工作

1. 为候选证据增加逐条接受/排除状态，并支持人工编写的本地论断。
2. 扩展多轮阅读计划，避免一次检索片段不足时形成过早结论。
3. 建立引文前向/后向追踪与重复检索计划。
4. 将检索批准、数据源状态、RIS 导入、全文导入和证据筛选接入普通用户桌面工作流。
