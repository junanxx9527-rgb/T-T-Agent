# T-T Agent

[English](README.md) · **简体中文**

[直接对照三种检查结果](https://junanxx9527-rgb.github.io/T-T-Agent/#zh) · [Skills.sh](https://www.skills.sh/junanxx9527-rgb/t-t-agent/tt-docx-audit)

**0.2.1 · Python 3.11+ · 本地 DOCX 格式检查**

[下载本地 DOCX 工具包](https://github.com/junanxx9527-rgb/T-T-Agent/releases/download/v0.2.1/tt-agent-docx-0.2.1.zip) · [使用自己的文档](QUICKSTART.md) · [版本与校验值](https://github.com/junanxx9527-rgb/T-T-Agent/releases/tag/v0.2.1) · [反馈](https://github.com/junanxx9527-rgb/T-T-Agent/issues/new)

在解压目录运行 `python -m pip install -r requirements-docx.txt` 安装依赖，再运行 `python quickstart.py`。已安装 uv 的用户也可直接运行 `uv run quickstart.py`。该流程只用生成的样例，不需要 Word 或模型密钥。

打开输出目录的 `report.html` 对照修复前后的实际问题。用自己的文件时默认只检查，需指定规则包，明确加上 `--repair-copy` 才会另存修复副本。报告可能含原文片段，请留在本地。

从参考文档学习规则，检查论文，另存修复副本，再按同一规则复检。每一步都有可检查的输出。

[在 Google Colab 打开](https://colab.research.google.com/github/junanxx9527-rgb/T-T-Agent/blob/main/examples/docx-audit.ipynb) · [在 GitHub 查看示例与实测输出](examples/docx-audit.ipynb)

## 安装 DOCX 检查技能

技能负责引导本地检查。上面的 DOCX 工具包需单独下载，实际稿件请使用已核对的规则包。

```bash
npx skills add junanxx9527-rgb/T-T-Agent --skill tt-docx-audit --project
```

## 用自带文档走一遍

在新虚拟环境中逐行执行。第一次检查发现问题时退出码为 1，可以继续执行修复。

```bash
git clone https://github.com/junanxx9527-rgb/T-T-Agent.git
cd T-T-Agent
python -m pip install -e .
python examples/create_demo.py
python -m tt_agent inspect outputs/demo/paper-with-errors.docx --rules examples/rules/basic-thesis.json --report outputs/demo/audit.json
python -m tt_agent fix outputs/demo/paper-with-errors.docx --rules examples/rules/basic-thesis.json --output outputs/demo/paper-fixed.docx --report outputs/demo/fix-report.json --fix-characters
python -m tt_agent inspect outputs/demo/paper-fixed.docx --rules examples/rules/basic-thesis.json --report outputs/demo/recheck.json
```

在自带的人工错误样例中，`basic-thesis.json` 规则检出 36 项，修复后复检为 0。此结果仅适用于该样例。处理真实论文前应检查模板与规则是否匹配，并人工复核分页、图表、公式和内容。PDF 导出另需兼容环境。

## 单独安装研究方向技能

[在 Skills.sh 查看研究方向技能](https://www.skills.sh/junanxx9527-rgb/t-t-agent/build-research-frontier)

在另一个项目内使用 Node.js、Git 和 Python。该技能负责研究资料组织，DOCX 修复仍需上面的完整仓库。

```bash
npx skills add junanxx9527-rgb/T-T-Agent --skill build-research-frontier --agent codex --project --copy
python .agents/skills/build-research-frontier/scripts/frontier_lab.py init --root local-data/academic-directions --direction "document layout analysis" --direction-id layout
```

检查 `local-data/academic-directions/layout/query-preview.json`，确认后再发起检索。初始化只生成本地预览。

## 研究与交付文档

研究方向前沿能力的入口见 [研究方向前沿 Skill](docs/RESEARCH_FRONTIER_SKILL.md)。它接受一个研究方向，在精确查询预览获批后检索公开前沿资料，并把论文、数据、实验、矛盾证据和候选空白沉淀到本地方向知识库。

从原始要求、证据、写作到最终 DOCX 验收的升级说明见
[完整学术交付升级](docs/ACADEMIC_DELIVERY_UPGRADE.md)；项目 Skill 入口为
`.agents/skills/complete-academic-delivery/`。

项目不以格式工具为终点。模型可替换的学术工作内核、导师方法沉淀、研究/证据/写作/格式
分层和长期验收边界见 [T-T Academic Core 长期愿景](docs/ACADEMIC_CORE_VISION.md)。Codex 是
首选控制器之一，不是唯一运行条件。

[完整命令、基准及工程说明（英文）](README.md#current-capabilities)

本仓库未声明标准开源许可证。如需再分发或商用，请先联系维护者。
