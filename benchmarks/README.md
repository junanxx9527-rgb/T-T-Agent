# 格式准确率基准

## 两类语料

- `development_fixture`：由项目内构造器生成，用于发现代码回归，不代表真实期刊分布。
- `independent_holdout`：未参与规则开发的真实 DOCX、对应官方要求和人工标注，
  才可用于测量跨模板准确率。

运行器会逐问题代码计算检出精确率和召回率，修复后重新检查残留，并验证源文件哈希、
输出可打开性及内容策略。纯格式案例必须保持完整内容指纹；授权结构/正文变化必须声明
修复后必含与禁含文本。报告还会把可自动修复项、修复后自动项残留和人工澄清阻塞项
分开统计，避免把“主动拒绝猜测”误写成自动修复失败。

## 开发基准

```powershell
python -m tt_agent benchmark benchmarks/format-mvp-development.json `
  --output output/benchmarks/development-run-001
```

当前稳定入口为 `output/benchmarks/format-mvp-development-current/`。其中：

- `report.json`：机器可读汇总、分类指标和逐案例差异。
- `report.md`：适合人工查看的验收报告。
- `cases/<id>/`：重新生成的源 DOCX、规则、修复结果和前后审计。

当前开发基准包含 11 个案例和 236 个显式标注问题。IEEE TQE 案例验证图号、
大写罗马表号和公式编号；它仍是项目内构造器生成的工程回归，不是真实期刊留出集。

首批国内模板另有独立开发回测：

```powershell
python -m tt_agent benchmark benchmarks/domestic-template-development.json `
  --output output/benchmarks/domestic-template-development-current
```

该清单包含 FCS、《电子与信息学报》、上海交通大学研究生论文和中国科学技术大学
本科论文的错误与合规样稿，共 8 个合成案例。它验证确定性规则、不确定项拦截和
合规样稿零误报，不能作为 96% 对外声明。

首批国际模板开发回测：

```powershell
.\.venv\Scripts\python.exe -m tt_agent benchmark `
  benchmarks/international-template-development.json `
  --output output/benchmarks/international-template-development-run-001
```

该清单包含 ACM Word 投稿格式族和 IEEE TQE v4 的错误与合规样稿，共 4 个案例、
98 个显式问题。出版社格式族与具体期刊规则的边界见
[`docs/INTERNATIONAL_FORMAT_KNOWLEDGE.md`](../docs/INTERNATIONAL_FORMAT_KNOWLEDGE.md)。

本机最新完整报告入口：

- `output/benchmarks/domestic-template-development-current/report.md`
- `output/benchmarks/international-template-development-current/report.md`

带 `iteration-*` 的目录用于重复性核对；`archive-previous-*` 仅保留更新前的旧开发报告，
日常验收无需查看。

## 私有真实留出集

真实留出集必须通过 `holdout init/add/freeze/combine` 建立。冻结过程绑定源 DOCX、
规则包和问题级标注文件的 SHA-256，并按代码和位置共同匹配检测结果。不能直接复制示例
清单、手填问题数量后宣称为真实准确率。

```powershell
.\.venv\Scripts\python.exe -m tt_agent benchmark `
  benchmarks/private-manifests/holdout-v1.json `
  --output output/benchmarks/holdout-v1
```

私有语料、私有清单和全部 `output/` 默认不进入版本控制。基准输出仍包含论文副本，
只能保存在用户授权的本地目录。

完整的盲标、冻结、零问题确认和多案例合并流程见
[`docs/HOLDOUT_ANNOTATION.md`](../docs/HOLDOUT_ANNOTATION.md)。

## 结果解释

开发基准的“同检测器修复率”表示修复后由同一检查器复检为合规，适合持续集成；
它不是独立人工复核。真实准确率报告必须同时注明文档数量、模板来源、问题数量、
未支持格式范围、人工标注方法和 `claim_boundary`，不能只报告一个百分比。
完整的 96% 判定口径见 [`docs/DOMESTIC_FORMAT_KNOWLEDGE.md`](../docs/DOMESTIC_FORMAT_KNOWLEDGE.md)。
