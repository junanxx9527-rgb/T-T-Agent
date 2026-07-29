# 真实留出集标注协议

## 目的

`development_fixture` 只能发现工程回归。正式的 95%/96%/99% 结论必须来自未参与规则
开发的真实 DOCX，并在运行检测器之前完成人工问题级标注。

留出集工具保证：

- 初始化过程不运行格式检测器；
- `document-map.json` 不保存论文正文，只保存段落序号、样式、字符数、文本 SHA-256、
  run 数、公式/图片存在状态和表格尺寸；
- 每个预期问题都有独立 ID、问题代码、类别、稳定位置和 `fixed/manual` 预期；
- 冻结时绑定源 DOCX、规则包和标注文件的 SHA-256；
- 冻结后任何文件变化都会在创建基准输出目录前阻断；
- 检测结果按问题代码和位置共同匹配，同代码错位置不计为真阳性。

私有论文放入 `benchmarks/private-corpus/`，标注工作区和冻结清单放入
`benchmarks/private-manifests/`。这两个目录已被 Git 忽略。

## 单案例流程

### 1. 初始化

```powershell
.\.venv\Scripts\python.exe -m tt_agent holdout init `
  benchmarks/private-corpus/sample-001.docx `
  --rules benchmarks/private-corpus/sample-001.rules.json `
  --workspace benchmarks/private-manifests/sample-001-annotation `
  --id sample-001 `
  --label "真实样本 001" `
  --category page `
  --category paragraph `
  --category typography
```

初始化后先用 Word/WPS 和官方规范人工检查论文。不要在冻结前运行 `inspect`、`fix` 或
`benchmark`。位置参数均从 1 开始，并与 `document-map.json` 中的 `number` 对应。

### 2. 逐项标注

```powershell
.\.venv\Scripts\python.exe -m tt_agent holdout add `
  --workspace benchmarks/private-manifests/sample-001-annotation `
  --code paragraph.alignment `
  --category paragraph `
  --outcome fixed `
  --paragraph 12 `
  --note "依据官方模板正文样式"
```

可用位置包括 `--paragraph`、`--run`、`--section`、`--table`、`--row`、`--cell`、
`--figure` 和 `--block`。`fixed` 表示期望自动修复后消失，`manual` 表示按规则应保留为
人工阻塞。每次命令只增加一个问题，不能用数量汇总代替问题级标注。

草稿标注可删除：

```powershell
.\.venv\Scripts\python.exe -m tt_agent holdout remove `
  --workspace benchmarks/private-manifests/sample-001-annotation `
  --annotation issue-0003
```

### 3. 冻结

```powershell
.\.venv\Scripts\python.exe -m tt_agent holdout freeze `
  --workspace benchmarks/private-manifests/sample-001-annotation `
  --manifest benchmarks/private-manifests/sample-001.json
```

零问题真实样本必须额外使用 `--confirm-clean`，防止漏标被误当成合规。冻结后标注不可修改；
需要纠正时应建立新修订工作区和新清单，旧版本归档。

## 合并与运行

将多个单案例清单合成一个真实留出集：

```powershell
.\.venv\Scripts\python.exe -m tt_agent holdout combine `
  --manifest benchmarks/private-manifests/sample-001.json `
  --manifest benchmarks/private-manifests/sample-002.json `
  --output benchmarks/private-manifests/journal-holdout-v1.json `
  --id journal-holdout-v1 `
  --name "目标期刊真实留出集 v1" `
  --claim-boundary "只代表本清单冻结的真实文档与规则版本"
```

运行：

```powershell
.\.venv\Scripts\python.exe -m tt_agent benchmark `
  benchmarks/private-manifests/journal-holdout-v1.json `
  --output output/benchmarks/journal-holdout-v1
```

报告同时给出代码汇总指标和位置级标注匹配指标。正式准确率结论必须公布文档数、模板版本、
标注问题数、位置级假阳性/假阴性、自动修复成功率、人工阻塞率和未支持范围。

## 当前边界

协议 v1 只允许 `content_policy=preserve`，适用于不改变论文字符内容的格式修复。
图表公式重编号等会改变字符的结构修复尚不能进入正式真实准确率分母；需要后续加入受控文本
差异标注后再开放，不能用普通格式许可绕过。
