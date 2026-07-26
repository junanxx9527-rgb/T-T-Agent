# 期刊模板目录

## 设计原则

模板目录用于把已经核验的格式知识沉淀为可复用资产。每个条目必须绑定具体刊物，保存：

- 模板 ID、刊物全名、出版方、版本和复核日期；
- 官方 HTTPS 来源；
- 可搜索别名；
- 当前引擎已支持范围；
- 尚未支持、必须人工核对的范围；
- 对应的可执行规则包。

宽泛词只用于搜索候选项。例如 `trans` 可以找到具体 Transactions 刊物，但不能自动代表
“所有 IEEE Transactions 通用格式”。用户仍需确认目标刊物和模板版本。

## 当前条目

`ieee-tqe-v4` 对应 IEEE Transactions on Quantum Engineering v4，来源为：

- IEEE Author Center 的 [IEEE Article Templates](https://journals.ieeeauthorcenter.ieee.org/create-your-ieee-journal-article/authoring-tools-and-templates/tools-for-ieee-authors/ieee-article-templates/)
- IEEE Author Center 的 [TQE Template v4 PDF](https://journals.ieeeauthorcenter.ieee.org/wp-content/uploads/sites/7/TQE_Template_v4.pdf)

复核日期为 2026-07-15。当前自动覆盖：

- 图题位于图片下方，使用连续阿拉伯数字；
- 表题位于表格上方，使用连续大写罗马数字；
- 公式使用连续阿拉伯数字并位于右侧。

当前不自动处理首页标题/作者区、单栏到双栏的语义分节、精确栏宽、摘要内容约束、
参考文献语义和图形文件提交要求。因此该条目标记为 `partial`，Agent 使用前仍会要求确认。

## 使用

```powershell
python -m tt_agent templates list
python -m tt_agent templates search trans
python -m tt_agent templates show ieee-tqe-v4
python -m tt_agent agent start paper.docx `
  --template ieee-tqe-v4 `
  --project output/my-tqe-paper
```

桌面端选择“模板”作为规范来源，再点击“选择”即可搜索并查看覆盖边界。模板规则会复制到
项目自己的 `rules/active-rule-pack.json`，后续会话不依赖目录文件被静默修改。
