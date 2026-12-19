# T-T Agent · Local DOCX audit kit 0.2.1

[English](#english) · [简体中文](#简体中文) · [Download ZIP](https://github.com/junanxx9527-rgb/T-T-Agent/releases/download/v0.2.1/tt-agent-docx-0.2.1.zip)

## English

Use Python 3.11 or later. Extract the ZIP and open a terminal in the folder containing `quickstart.py`. In a fresh virtual environment run

```bash
python -m pip install -r requirements-docx.txt
python quickstart.py
```

With [uv](https://docs.astral.sh/uv/) installed, `uv run quickstart.py` handles both steps in an isolated environment. Installing dependencies needs network access unless cached. No Word, API key or cloud upload is required for inspection.

**Read the result.** Open `report.html` in the folder printed by the command. The generated document has 36 findings under the example rules, including a width of 18 cm where the rule expects 21 cm. Its repaired copy has zero remaining findings in this example. Only this synthetic sample enables character edits. The sample rules are illustrative and have no institutional authority.

### Check a real document

Inspect a trusted, local DOCX using an approved T-T Agent JSON rule pack. Replace the paths. Output directories must be new. Keep original drafts and reports outside shared folders.

```bash
python quickstart.py "paper.docx" --rules "department.json" --output first-review
```

Read the expected and actual values. Location indexes in HTML start at one. To create a formatted copy in a different output directory, explicitly opt in.

```bash
python quickstart.py "paper.docx" --rules "department.json" --repair-copy --output second-review
```

Look for `repaired.docx`, `before.json`, `after.json` and `report.html`. Review pagination and equations in your editor. User documents keep character edits disabled, so some findings can remain. Paths may appear in terminal output and reports can include document excerpts. Never post these to public issues.

For a new rule pack, see [the full project](https://github.com/junanxx9527-rgb/T-T-Agent#quick-start). If you only have a template, check any inferred rules against the written requirements before applying them. This kit targets the audit entry point. Use the full checkout for the desktop workspace or research features.

## 简体中文

使用 Python 3.11 以上版本（含 3.11）。解压后进入含 `quickstart.py` 的目录。建议使用独立虚拟环境，先运行 `python -m pip install -r requirements-docx.txt`，再运行 `python quickstart.py`。已安装 uv 可改用 `uv run quickstart.py`。首次下载依赖需要网络。检查过程不需要 Word 或模型密钥，无需上传文档。

打开命令输出目录中的 `report.html`，可看到样例纸张宽度为 18 厘米，规则要求 21 厘米。该人工样例检出 36 项，开启字符修复后复检为 0。示例规则不代表任何学校的正式要求。

**使用自己的文档**　将上面示例中的 `paper.docx` 和 `department.json` 替换为可信的本地文档及已核准的 T-T Agent 规则包。第一次检查默认不修复。需要另存副本时再加 `--repair-copy` 并指定新目录。用户文档不启用字符修改，保留的检查项需人工判断。已有输出目录会被拒绝，避免覆盖。HTML 位置从 1 开始计数。

用 Word 或 WPS 另行检查分页、公式和最终内容。报告可能包含原文，不要在公开反馈中上传。工具包聚焦本地 DOCX 检查，桌面和研究功能请使用完整项目。

[Feedback / 匿名化反馈](https://github.com/junanxx9527-rgb/T-T-Agent/issues/new) · Contact the maintainer before redistribution or commercial use. 再分发或商用前请联系维护者。
