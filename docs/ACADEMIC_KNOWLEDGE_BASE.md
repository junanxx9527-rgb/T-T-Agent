# 通用学术导师知识库 v1

## 目标与边界

这个知识库把“普通科研导师应具备的通用判断能力”外置为 Agent 可检索的本地知识快照，重点不是储存大量论文全文，而是让 Agent 在面对研究问题时能稳定完成以下动作：

- 把宽泛想法拆成可研究、可证伪、可验收的问题；
- 建立主张、设计、证据和结论之间的对应关系；
- 检查检索覆盖、矛盾证据、新颖性边界和引用真实性；
- 识别设计错配、因果越界、测量问题和统计误读；
- 区分探索与确证、开放与隐私、材料可用与结果被复现；
- 识别作者资格、AI 使用、伦理审批和科研诚信红线；
- 像导师一样给出优先级、追问、下一决策和验收条件，而不只改格式。

第一版不包含任何特定领域的前沿深度，也不替代真实导师提供的实验条件、组织责任、机会网络、人际支持、统计咨询、伦理审查或法律意见。

## 本地结构

唯一正式数据入口是 `tt_agent/academic_knowledge_data/`：

```text
academic_knowledge_data/
├── manifest.json                 # 绑定全部文件 SHA-256 的只读快照
├── sources.jsonl                 # 来源、许可、适用领域、复查周期和使用边界
├── cards/
│   ├── problem_framing.jsonl
│   ├── literature_evidence.jsonl
│   ├── study_design.jsonl
│   ├── statistics.jsonl
│   ├── open_reproducible.jsonl
│   └── integrity_writing_mentoring.jsonl
└── evals/
    ├── holdout.jsonl             # 在知识卡之前冻结的 16 个能力场景
    └── mentor_parity_rubric.json # 后续真实导师盲评协议
```

每张知识卡都必须包含适用研究范式、能力标签、指导原则、导师追问、检查项、红旗、限制、来源 ID 和复查日期。来源正文不进入仓库；版权受限来源只能保存链接并做提炼，不得被后续流程误当成可批量摄取的全文。

## 使用入口

在项目根目录的正式 `.venv` 中运行：

```powershell
.\.venv\Scripts\python.exe -m tt_agent knowledge status
.\.venv\Scripts\python.exe -m tt_agent knowledge search "观察性相关能否证明因果"
.\.venv\Scripts\python.exe -m tt_agent knowledge guide "我的模型在测试集上反复调参后领先 0.4%"
.\.venv\Scripts\python.exe -m tt_agent knowledge eval --output output\academic-knowledge-eval.json
```

工作区提供两个只读 RPC：

- `knowledge.status`
- `knowledge.guide`

自然语言主入口可直接使用：

```text
导师式分析 观察性相关能否证明因果？
用学术知识库分析 我只有 18 个样本，实验应先检查什么？
科研导师建议 我怎样验证“智能体自动做科研”这个想法？
```

这三种显式命令全程使用本地知识快照，不联网，也不读取用户论文正文。模型对话规划器另有一个只读的 `knowledge.build_guidance` 工具；如果由外部模型理解自然语言，仍沿用项目原有的精确预览与一次性外发批准，知识读取本身不需要联网批准。

## 快照维护

修改来源或知识卡后，必须重新生成清单并读回校验：

```powershell
.\.venv\Scripts\python.exe scripts\build_academic_knowledge.py
.\.venv\Scripts\python.exe scripts\build_academic_knowledge.py --check
```

来源合规审计：

```powershell
.\.venv\Scripts\python.exe C:\Users\19178\.codex\skills\analyze-and-create-skills\scripts\learning_lab.py audit-sources `
  --input tt_agent\academic_knowledge_data\sources.jsonl `
  --output output\academic-knowledge-source-audit.json
```

当前来源中，明确开放许可的条目可作为摄取候选；其余条目保持 `restricted + distill_only`，只能链接、引用和提炼。来源超过自己的 `refresh_interval_days` 后，`knowledge status` 会变成 `refresh_due`，不能无声继续当作当前版本。

## 评测解释

自动回测只测两件事：

1. 快照文件、来源引用和哈希是否完整；
2. 冻结场景在前 8 张卡内能否检索到全部必需能力标签。

这不是导师能力评测。真正回答“Agent + 知识库是否接近普通导师”，必须使用 `mentor_parity_rubric.json`：至少 30 个未参与开发的案例，对同一 Agent 的无知识库版本、知识库版本和至少两名真实导师或博士后研究者的匿名回答做独立盲评，并公开失败案例。没有完成这一步之前，只能说“基础知识平台已建立并通过检索覆盖测试”，不能说“已达到导师水平”。

## v1 已知缺口

- 没有特定学科的理论谱系、经典争论、实验设备经验和期刊圈层判断；
- 没有数学证明、复杂因果推断、高级统计模型或特定定性传统的完整教材；
- 词法检索对未见过的中文表达仍可能漏召回；
- 尚未完成真实导师对照盲评；
- 尚未在前端设计独立的知识卡与来源浏览界面；
- 知识库只提供判断依据，真正的方向发现、前沿论文检索与长期导师式跟踪仍属于后续 Skill 或工作流。
