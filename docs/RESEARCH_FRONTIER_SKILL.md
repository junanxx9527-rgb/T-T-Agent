# 研究方向前沿 Skill

`build-research-frontier` 把一个研究方向变成 Agent 可持续使用的本地方向能力。它不复制基础学术知识库，也不把“热门”当成“优质”；它保存可追溯的论文、数据、实验、调查、软件、书籍、标准、矛盾证据和待验证研究空白。

## 最终入口

- 可版本管理源码：`skill-packages/build-research-frontier/`
- Codex 自动发现副本：`.agents/skills/build-research-frontier/`
- 方向数据：`local-data/academic-directions/<direction_id>/`
- Creator 需求合同：`.skill-lab/analyze-and-create-skills/creation-briefs/build-research-frontier.json`
- 冻结评测：`.skill-lab/analyze-and-create-skills/evals/build-research-frontier-v1.json`

在对话中可以显式说：

```text
用 $build-research-frontier 为“智能体长期任务规划”建立方向知识库。
```

也可以直接描述建立、刷新、检查、评分或迭代某一方向知识库的需求，由 Codex 根据 Skill 描述匹配。

## 三段式联网边界

1. 本地准备：定义方向、查询式、平台、字段、数量和停止规则，生成 `query-preview.json`。
2. 单次批准：用户看到精确预览后批准；批准绑定预览 SHA-256，预览一改即失效。
3. 真正执行：`begin-execution` 消耗批准并绑定本次执行；之后才允许 Agent 使用可用网络工具检索并入库。

配置了 API 密钥、之前批准过别的检索、或者只说“继续”，都不等于本次联网批准。

## 方向知识库组成

- 10–20 篇多角色核心论文，而不是只按引用量排序；
- 数据集、基准、软件与可复现实物；
- 实验方案、调查工具、样本、指标、结果和限制；
- 反例、失败、复现、矛盾与撤回/更正状态；
- 主张—证据关系、候选空白与可证伪实验；
- 内容寻址快照、稳定版本和回滚前驱。

商业平台中未确认公共授权接口的内容只接受用户合法导出的 RIS 或文件。默认只存元数据、标识符、哈希和 Agent 自己的转述；私有全文不进入 Skill，也不默认外发。

## 评分与迭代

每次结果可按前沿覆盖、来源质量、可追溯性、矛盾覆盖、研究可行动性、噪声控制六项打 1–5 分。只有用户同意，反馈才写入方向目录。

一次评分不会改稳定 Skill。相同失败至少出现 5 次且覆盖 2 个方向，或用户明确要求时，系统才生成候选迭代；候选必须通过冻结回归并由用户明确接受，旧版始终保留回滚入口。

## 验证

```powershell
$env:PYTHONUTF8='1'
.\.venv\Scripts\python.exe -m unittest tests.test_build_research_frontier_skill -v
.\.venv\Scripts\python.exe C:\Users\19178\.codex\skills\.system\skill-creator\scripts\quick_validate.py skill-packages\build-research-frontier
```

如果新 Skill 没有立即出现在 Codex 技能列表，重启 Codex 后再检查。
