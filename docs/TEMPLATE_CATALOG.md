# 学术格式模板目录

## 目录原则

模板知识按两个主轴组织：

- 国内期刊：`地区 / 学科 / 具体刊物 / 版本`
- 学位论文：`地区 / 培养层次 / 学校 / 版本`
- 国际投稿：`出版社格式族 / 具体期刊或会议覆盖 / 文章类型 / 版本`

评价分区、SCI、EI、核心期刊等只作为检索标签，不是排版规则。每个可执行条目必须绑定
具体刊物或学校、文档类型、版本、复核日期和官方 HTTPS 来源。公开发表论文可用于验证，
不能代替作者指南或官方模板成为唯一规则来源。

每个国内资料夹包含：

- `profile.json`：分类、证据、验证样本、自动检查范围和人工检查边界；
- `rule-pack.partial.json`：当前引擎可以确定执行的规则；
- 官方文件的 SHA-256 只记录在元数据中，第三方文档本身不打包进程序。

## 当前国内条目

| 模板 ID | 分类 | 证据版本 | 当前自动范围 |
| --- | --- | --- | --- |
| `hep-fcs-word-2025` | 国内期刊 / 计算机科学 / FCS | 2025 Word 模板 | 图题、公式编号、三线表澄清 |
| `jeit-submission-2026` | 国内期刊 / 电子信息 / 电子与信息学报 | 2025 须知 + 2026 通知 | 正文、图表题注、三线表澄清 |
| `sjtu-graduate-thesis-2025` | 学位论文 / 研究生 / 上海交通大学 | 2025 指南 + 2024 Word 模板 | 页面、三级标题、图表公式位置 |
| `ustc-undergraduate-thesis-2025` | 学位论文 / 本科 / 中国科学技术大学 | 2025 质量标准 | 页面、三级标题、正文、题注、公式位置 |

所有条目目前均为 `partial`。没有唯一答案的规则不会由 Agent 猜测，例如三线表精确线宽、
正文可选字号、连续或分章编号、院系覆盖模板和固定磅值行距。

## 当前国际条目

| 模板 ID | 层级 | 证据版本 | 当前自动范围 |
| --- | --- | --- | --- |
| `acm-word-submission-2026` | 出版社格式族 / ACM Word 投稿 | 2026-07-29 官方 DOCX/PDF 快照 | 命名样式、图表题注位置与连续编号 |
| `ieee-tqe-v4` | 具体期刊 / IEEE TQE | TQE v4 官方模板 | 图题、罗马表号、公式编号 |

ACM 条目不是任意 ACM venue 的完整规则；启动前仍需确认目标期刊或会议覆盖要求。
模板详情会返回 `font_environment`。官方字体缺失时可执行 DOCX 检查，但 PDF 字形精确验收
必须保持阻塞。`ieee-tqe-v4` 只对应 TQE v4，不代表所有 IEEE Transactions。

国际候选队列与证据边界见
[`INTERNATIONAL_FORMAT_KNOWLEDGE.md`](INTERNATIONAL_FORMAT_KNOWLEDGE.md)。

## 使用

```powershell
python -m tt_agent templates list
python -m tt_agent templates search 本科毕业论文
python -m tt_agent templates search 电子科学与技术
python -m tt_agent templates search ACM
python -m tt_agent templates show jeit-submission-2026
python -m tt_agent agent start paper.docx `
  --template sjtu-graduate-thesis-2025 `
  --project output/my-thesis
```

模板规则会复制到项目的 `rules/active-rule-pack.json`，避免目录更新静默改变既有项目。

## 扩展门槛

新增条目必须完成以下事项：

1. 官方作者指南或模板可追溯，记录访问日期和下载文件 SHA-256。
2. 把要求拆成唯一可执行、需要用户选择、只能人工检查三类。
3. 对可执行规则添加非私密开发样稿和问题级标注。
4. 用至少一份未参与规则开发的真实 DOCX 做人工留出复核。
5. 官网更新时新增版本，不静默覆盖旧规则。

候选刊物只有在以上证据完成后才进入活动目录，不能先创建“看起来像真的”规则。
`domestic/index.json` 中的 `candidate_queue` 记录已确认的官方入口和待办状态，但候选项
不会被 `templates search` 返回，也不能启动格式项目。
