# 国际格式知识库与回测边界

## 组织方式

国际模板采用两层结构：

1. 出版社格式族记录可复用的投稿工作流与公共样式，例如 ACM Word 投稿模板。
2. 具体期刊或会议条目只记录目标刊物、文章类型和版本带来的覆盖规则。

出版社格式族不能替代目标期刊要求。分区、SCI、EI 和学术影响力只作为检索标签，
不生成排版规则。

## 当前活动条目

### ACM Word Submission Template

- 模板 ID：`acm-word-submission-2026`
- 层级：`publisher_family`
- 证据：ACM 官方作者页面、官方 DOCX 和官方模板 PDF
- 快照日期：2026-07-29
- 自动范围：ACM 命名样式的字体、字号、颜色、粗斜体、对齐、固定磅值行距、
  固定磅值首行缩进、段前段后和分页控制；图题位于图下、表题位于表上；
  图表按阿拉伯数字连续编号
- 人工范围：目标 venue 覆盖要求、编号公式布局与交叉引用、CCS/ORCID/替代文本、
  TAPS 验证和最终生成版式

官方入口：

- <https://www.acm.org/publications/authors/submissions>
- <https://www.acm.org/binaries/content/assets/publications/taps/acm_submission_template.docx>
- <https://authors.acm.org/binaries/content/assets/publications/taps/acm_layout_submission_template.pdf>

官方模板要求 `Linux Libertine O` 与 `Linux Biolinum O`。模板详情接口会检测当前
Windows 字体环境；缺失时标记为 `blocked`，不能宣称 PDF 字形精确。

### IEEE Transactions on Quantum Engineering

- 模板 ID：`ieee-tqe-v4`
- 层级：`publication`
- 自动范围：图题、罗马表号、公式编号与当前引擎支持的公式居中/右编号布局
- 人工范围：双栏语义分节、标题作者区、摘要内容和参考文献等未编码要求

该条目只适用于 TQE v4，不是所有 IEEE Transactions 的通用模板。

## 候选队列

`tt_agent/template_data/international/index.json` 当前记录 IEEE TSE、IEEE TPAMI、
MDPI Sensors、Elsevier Information Sciences、Nature Communications 和 Wiley
Expert Systems 的官方入口与证据待办。候选条目不会被 `templates search` 当作活动模板，
也不能用于启动格式项目。

## 开发回测

```powershell
.\.venv\Scripts\python.exe -m tt_agent benchmark `
  benchmarks/international-template-development.json `
  --output output/benchmarks/international-template-development-run-001
```

当前开发清单包含 ACM 与 IEEE TQE 的错误样稿和合规样稿，共 4 个案例、98 个问题。
三轮回测的汇总、逐案例问题代码和复检结果完全一致：98/98 检出、98/98 自动修复后清零，
合规样稿零误报，源文件和内容策略全部通过。

最新报告入口为
`output/benchmarks/international-template-development-current/report.md`。

修复后的 ACM 错误样稿已通过本机 Microsoft Word 导出为 1 页 PDF，并进行页面渲染复核。
对齐、缩进、段落间距和题注位置正常；因官方字体仍未安装，该复核不包含最终字形精确声明。

这些样稿由项目代码生成，只能证明已编码规则具有确定性，不能证明真实国际投稿准确率
达到 96%。正式结论仍需要未参与规则提取的真实 DOCX、冻结的人工问题级标注和独立视觉复核。
