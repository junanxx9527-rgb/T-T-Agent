# 格式准确率基准

## 两类语料

- `development_fixture`：由项目内构造器生成，用于发现代码回归，不代表真实期刊分布。
- `independent_holdout`：未参与规则开发的真实 DOCX、对应官方要求和人工标注，
  才可用于测量跨模板准确率。

运行器会逐问题代码计算检出精确率和召回率，修复后重新检查残留，并验证源文件哈希、
输出可打开性及内容策略。纯格式案例必须保持完整内容指纹；授权结构/正文变化必须声明
修复后必含与禁含文本。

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

## 私有真实留出集

1. 将真实论文副本放入 `benchmarks/private-corpus/`。
2. 为每篇论文准备来自官方规范的已确认 JSON 规则包。
3. 在看到本轮引擎结果前，由人工记录期望问题代码、数量和类别。
4. 复制 `independent-holdout.example.json` 到 `benchmarks/private-manifests/`，
   改成真实相对路径与标注。
5. 冻结引擎与清单后运行基准；失败案例不得直接改标注来迁就实现。

```powershell
python -m tt_agent benchmark `
  benchmarks/private-manifests/holdout-v1.json `
  --output output/benchmarks/holdout-v1
```

私有语料、私有清单和全部 `output/` 默认不进入版本控制。基准输出仍包含论文副本，
只能保存在用户授权的本地目录。

## 结果解释

开发基准的“同检测器修复率”表示修复后由同一检查器复检为合规，适合持续集成；
它不是独立人工复核。真实准确率报告必须同时注明文档数量、模板来源、问题数量、
未支持格式范围、人工标注方法和 `claim_boundary`，不能只报告一个百分比。
