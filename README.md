# T-T Agent

**English** · [简体中文](README.zh-CN.md)

[Compare sample reports](https://junanxx9527-rgb.github.io/T-T-Agent/#en) · [Skills.sh](https://www.skills.sh/junanxx9527-rgb/t-t-agent/tt-docx-audit)

**0.2.1 · Python 3.11+ · Local DOCX workflow**

[Download the DOCX kit](https://github.com/junanxx9527-rgb/T-T-Agent/releases/download/v0.2.1/tt-agent-docx-0.2.1.zip) · [Check your own file](QUICKSTART.md) · [Release and checksum](https://github.com/junanxx9527-rgb/T-T-Agent/releases/tag/v0.2.1) · [Feedback](https://github.com/junanxx9527-rgb/T-T-Agent/issues/new)

In the extracted folder run `python -m pip install -r requirements-docx.txt` and then `python quickstart.py`. With uv, just run `uv run quickstart.py`. The sample requires neither Word nor a model key.

Open `report.html` in the new output folder to compare findings. For your own document, supply a rule pack. Inspection is the default and `--repair-copy` opts into a separate repaired file. Keep reports private because they can contain document excerpts.

A thesis office sends a template. A student sends a draft. T-T Agent can extract formatting rules, report where the draft diverges and write a corrected copy with an audit trail.

[Open in Google Colab](https://colab.research.google.com/github/junanxx9527-rgb/T-T-Agent/blob/main/examples/docx-audit.ipynb) · [Read the notebook and saved results on GitHub](examples/docx-audit.ipynb)

## Install the DOCX audit skill

This skill guides a local audit. Download the DOCX kit separately and use an approved rule pack for your own draft.

```bash
npx skills add junanxx9527-rgb/T-T-Agent --skill tt-docx-audit --project
```

## Reproduce the bundled example

Use a fresh virtual environment. Run each line individually. The first inspection intentionally exits with code 1 when it finds issues.

```bash
git clone https://github.com/junanxx9527-rgb/T-T-Agent.git
cd T-T-Agent
python -m pip install -e .
python examples/create_demo.py
python -m tt_agent inspect outputs/demo/paper-with-errors.docx --rules examples/rules/basic-thesis.json --report outputs/demo/audit.json
python -m tt_agent fix outputs/demo/paper-with-errors.docx --rules examples/rules/basic-thesis.json --output outputs/demo/paper-fixed.docx --report outputs/demo/fix-report.json --fix-characters
python -m tt_agent inspect outputs/demo/paper-fixed.docx --rules examples/rules/basic-thesis.json --report outputs/demo/recheck.json
```

| Input | Findings with `basic-thesis.json` |
| --- | ---: |
| Generated paper with deliberate errors | 36 |
| Rechecked copy after repair | 0 |

These counts describe the bundled example only. Test your own template on a copy and check the rendered pages. A clean formatting report cannot establish research quality or journal acceptance.

## Standalone research skill

[View the research skill on Skills.sh](https://www.skills.sh/junanxx9527-rgb/t-t-agent/build-research-frontier)

For an evidence map, run these in a **separate project** with Node.js, Git and Python. The standalone skill covers research planning. DOCX repair requires the full checkout above.

```bash
npx skills add junanxx9527-rgb/T-T-Agent --skill build-research-frontier --agent codex --project --copy
python .agents/skills/build-research-frontier/scripts/frontier_lab.py init --root local-data/academic-directions --direction "document layout analysis" --direction-id layout
```

Review `local-data/academic-directions/layout/query-preview.json` before approving any search. The controller creates a local preview and makes no network request.

[Research frontier](docs/RESEARCH_FRONTIER_SKILL.md) · [Academic delivery](docs/ACADEMIC_DELIVERY_UPGRADE.md) · [Workspace](docs/WEB_WORKSPACE.md)

## Current capabilities

- Extract a reusable rule pack from a reference DOCX.
- Learn paragraph typography by Word section and conservative semantic region so
  cover and body rules do not collide merely because they share a style name or section.
- Combine a controlling reference DOCX with explicit written requirements; expose
  field-level conflicts and rebuild the execution plan after the user's decision.
- Save a final template-fidelity report for reference-DOCX projects; deterministic
  structure checks remain explicitly separate from rendered-page acceptance. Such
  projects stop in `final_review` until Word/WPS or PDF output is explicitly accepted.
- Inspect page margins, paragraph layout, and run-level typography.
- Control heading/body pagination with keep-with-next, keep-together, widow control, and page-break-before rules.
- Apply section-aware header/footer distances, different-first-page settings, page-number formats/restarts, and alignment of existing PAGE fields.
- Inspect and repair simple inline-picture width or maximum width and paragraph alignment while preserving the displayed aspect ratio.
- Produce a machine-readable JSON audit report.
- Repair supported issues in a new DOCX without changing document text.
- Re-inspect the repaired file and optionally export it to PDF through local
  Microsoft Word or WPS Writer on Windows.
- Run the complete human-in-the-loop workflow from a local Windows desktop app.
- Use the React/WebView2 Agent workspace for formatting, literature research,
  local full-text evidence, synthesis approval, and language-candidate review.
- Drive tasks through a locally persisted natural-language conversation, with
  file/output controls and approvals embedded in the Agent thread.
- Attach research, format, and language child projects to one persistent real-task
  Evaluation Run with redacted RPC trace, candidate/confirmed issues, human
  interventions, failures, artifact lineage, stage snapshots, and Markdown reports.
- Use an optional hash-bound API conversation planner for free-form requests;
  preview exact user data first, then separately confirm any proposed tool.
- Use a hash-verified, fully local general academic-supervision knowledge snapshot
  for problem framing, literature judgment, study design, statistics, reproducibility,
  integrity, writing, and mentor-style review. See
  [`docs/ACADEMIC_KNOWLEDGE_BASE.md`](docs/ACADEMIC_KNOWLEDGE_BASE.md).
- Manage model endpoints and Windows current-user DPAPI-encrypted API keys without
  returning plaintext credentials through the local RPC API.
- Resolve all model providers through one capability and credential contract; compatible
  endpoints can never inherit `OPENAI_API_KEY` and must use an independent credential.
- Compile common TXT, Markdown, DOCX, and text-PDF requirements into traceable rules.
- Check figure/table caption placement and continuous figure, table, and equation numbering.
- Check and conservatively repair uppercase Roman table numbering such as `TABLE I`.
- Reset figure/table `chapter-item` and equation `chapter.item` numbering from level-1 headings.
- Compile, inspect, and repair precise three-line table borders without changing cell content or merges.
- Format table alignment, cell vertical alignment, table typography, and distinct header/body paragraph alignment and boldness.
- Set exact table/column widths, fixed or automatic layout, and per-cell margins while preserving merged-cell spans.
- Repeat an explicit number of header rows across pages, prevent row splitting, and keep an existing table caption with its table.
- Center supported inline OMML equations and right-align their existing numbers to each section's text area.
- Prepare one-time, hash-bound external model requests without sending paper content.
- Prepare, approve, and execute hash-bound public literature metadata searches;
  merge Crossref, Semantic Scholar, OpenAlex, PubMed, and local RIS results.
- Run annotated development or independent-holdout benchmarks with per-category metrics,
  source-integrity checks, and explicit accuracy-claim boundaries.
- Search a local, source-traceable publication template catalog and start the Agent from a
  selected template while preserving explicit partial-coverage warnings.

The core engine is editor-independent. Word and WPS integrations will be thin
adapters over the same inspection and repair APIs.

## Windows Agent workspace

After installing the dependencies in `.venv`, double-click `启动-T-T-Agent.cmd`, or run:

```powershell
.\.venv\Scripts\python.exe -m tt_agent workspace
```

The launcher prefers the project `.venv`, which contains the Windows
`pywebview` dependency. Recreate the source environment with
`python -m venv .venv` and `.\.venv\Scripts\python.exe -m pip install -e ".[test]"`
when dependencies change.

The React/WebView2 workspace uses conversation as its primary interaction and keeps
the format, research, and language surfaces as precise execution and audit views.
It supports creating or reopening local projects. The format surface supports selecting a
requirements file/reference DOCX/catalog template/rule pack/hash-verified private rule;
the service layer can also combine a reference DOCX with written requirements,
reviewing every permission question, running exactly one verified stage at a time,
opening its DOCX and audit, explicitly accepting or rejecting it with a note, and
opening the template preview, final DOCX, PDF, audit report, or project folder.

The research surface prepares query approvals, imports RIS and local PDF/DOCX/EPUB files,
shows local evidence excerpts, and creates separately approved synthesis requests. The
language surface reviews local candidates and lets the user select exact paragraphs for
a separately approved model request. It never
overwrites an existing Agent session. Use `--project` to open a known project immediately:

```powershell
python -m tt_agent workspace --project output/my-paper
```

The legacy Tk engineering workspace remains available through
`python -m tt_agent desktop`. Architecture, privacy, frontend research, and build details
are in [`docs/WEB_WORKSPACE.md`](docs/WEB_WORKSPACE.md),
[`docs/AGENT_CONVERSATION.md`](docs/AGENT_CONVERSATION.md), and
[`docs/FRONTEND_PRODUCT_RESEARCH.md`](docs/FRONTEND_PRODUCT_RESEARCH.md).

## Real-task evaluation runs

An Evaluation Run is a sidecar around existing research, format, and language
projects; it does not replace their session files or change Agent behavior. Create
the run root first, then place normal Agent project directories beneath it. Any
allowlisted workspace RPC issued inside an active run is recorded with a redacted
input/result summary. In a project conversation, `/issue 这里把推断当成了事实`
creates a Candidate Issue linked to the current stage and recent observable context.

```powershell
.\.venv\Scripts\python.exe -m tt_agent evaluation create `
  --run "output/course-projects/B001" `
  --id B001 `
  --name "HUTB AI Market Research Course Project" `
  --course-task "湖南工商大学《人工智能市场调研》课程设计" `
  --repo . `
  --source "D:\path\to\course-guide.pdf"

.\.venv\Scripts\python.exe -m tt_agent evaluation activate --run "output/course-projects/B001"
.\.venv\Scripts\python.exe -m tt_agent evaluation status --run "output/course-projects/B001"
.\.venv\Scripts\python.exe -m tt_agent evaluation report --run "output/course-projects/B001"
```

The baseline records the Git commit, dirty-worktree evidence, source-tree hash,
Agent version, model configuration state, and course-source hashes. Trace data and
Issue data remain separate. Secrets are redacted by key and common token patterns;
hidden model reasoning is neither requested nor stored. See
[`docs/EVALUATION_RUNS.md`](docs/EVALUATION_RUNS.md) and
[`docs/B001_EVALUATION_READINESS.md`](docs/B001_EVALUATION_READINESS.md).

New projects require a new or empty destination directory, so unrelated files cannot
be mixed into an Agent project. Result menu entries follow the files that actually
exist, and a failed local conversion can be retried without rerunning document repair:

```powershell
python -m tt_agent agent retry-pdf --project output/my-paper --provider wps
```

分页调整后可只刷新目录页码，并把结果写入新文档：

```powershell
python -m tt_agent refresh-toc-pages paper.docx `
  --output paper.toc-refreshed.docx `
  --provider wps `
  --report toc-refresh.json
```

该命令只更新目录的缓存页码，拒绝覆盖源 DOCX，并验证目录之外的文字保持不变。
格式要求中的“摘要与正文分页、参考文献另起一页、附录另起一页”会编译为语义化段前分页规则；
“单一附录不使用字母编号”会进入需显式文字修复授权的检查项。

PDF commands accept `--provider auto|word|wps`. `auto` tries Word and then WPS,
validates the PDF header and page boxes, protects the source DOCX hash, and records
the actual provider and all attempts in `final/pdf-export.json`.

The current Windows x64 package contains the React/WebView2 workspace, local
conversation router, approval-bound API planner, and the compatibility Tk entry:

```text
release/T-T-Agent-Windows-x64.zip
release/SHA256SUMS.txt
release/T-T-Agent-Windows-x64.verification.json
```

The archive was rebuilt on 2026-07-18 and independently revalidated from an extracted
copy. The build is reproduced with `scripts/build_windows_portable.ps1 -Clean`; it
runs the frozen environment, template-catalog, and conversation-capability checks,
then compares the packaged executable hash after extraction. See
[`docs/WINDOWS_PORTABLE.md`](docs/WINDOWS_PORTABLE.md).

Inspect the source build's provider contracts without sending data or reading credentials:

```powershell
python -m tt_agent model providers
```

Source installations can run the same environment check directly:

```powershell
.\.venv\Scripts\python.exe -m tt_agent doctor --output output/doctor/doctor.json
```

The desktop document row also has an `活动文档` menu for importing the saved
active DOCX path from Microsoft Word or WPS Writer. The bridge reads only local
document metadata and never saves, closes, or edits the open document. Unsaved
changes and legacy `.doc` files are rejected. The same check is available from CLI:

```powershell
python -m tt_agent editor active --editor word
python -m tt_agent editor active --editor wps
python -m tt_agent editor open output/my-paper/final/paper.formatted.docx --editor word
python -m tt_agent editor open output/my-paper/final/paper.formatted.docx --editor wps
```

See [`docs/EDITOR_BRIDGE.md`](docs/EDITOR_BRIDGE.md) for its privacy contract and
current editor-integration boundary.

## Publication template catalog

Catalog entries retain official source URLs, evidence hashes, classifications, review
dates, supported rules, and unsupported requirements. Search results never silently
treat a broad ranking or alias as a generic publication template:

```powershell
python -m tt_agent templates list
python -m tt_agent templates search trans
python -m tt_agent templates search 本科毕业论文
python -m tt_agent templates search 电子科学与技术
python -m tt_agent templates show ieee-tqe-v4
python -m tt_agent agent start paper.docx `
  --template ieee-tqe-v4 `
  --project output/my-tqe-paper
```

The catalog now includes four verified-partial domestic profiles: FCS 2025,
《电子与信息学报》2026、上海交通大学研究生学位论文 2025 and 中国科学技术大学
本科毕业论文 2025. IEEE TQE v4 remains available as a publication-specific
international profile. See
[`docs/TEMPLATE_CATALOG.md`](docs/TEMPLATE_CATALOG.md).

## Format benchmark

The reproducible development benchmark regenerates eleven DOCX fixtures and compares
every expected issue code before and after repair:

```powershell
python -m tt_agent benchmark benchmarks/format-mvp-development.json `
  --output output/benchmarks/my-development-run
```

The local report path is
`output/benchmarks/format-mvp-development-current/report.md`.
The first domestic profiles have a separate generated regression manifest at
`benchmarks/domestic-template-development.json`.
This corpus is explicitly marked `development_fixture`; it cannot support claims
about arbitrary schools or journals. Private real-paper evaluation uses
the blind annotation and SHA-256 freeze workflow documented in
[`docs/HOLDOUT_ANNOTATION.md`](docs/HOLDOUT_ANNOTATION.md). Independent
holdouts are matched by issue code and document location, so a correct code
reported at the wrong paragraph, table, figure, or section is not counted as
a true positive.

## Literature discovery

Literature discovery is a separate, auditable local session. `start` only writes an
exact query preview and never contacts a provider. After reviewing that file, the
user approves one execution; any later query or preview change invalidates approval:

```powershell
python -m tt_agent research start "neural decoders for quantum error correction" `
  --project output/my-research `
  --provider crossref `
  --provider semantic-scholar `
  --limit 20
python -m tt_agent research approve --project output/my-research
python -m tt_agent research run --project output/my-research
```

CNKI, Wanfang, and other platforms without a confirmed public integration are not
scraped. Their user-authorized RIS exports can be merged locally without any network
permission:

```powershell
python -m tt_agent research import-ris cnki-export.ris `
  --project output/my-research --source-label CNKI-export
```

Only query text and configured provider credentials leave the machine during an
approved search. Local DOCX/PDF/EPUB files, paper full text, and RIS content are excluded.
The current output is a deduplicated metadata report, not full-text reading or an
evidence-backed literature review. See [`docs/RESEARCH_MODULE.md`](docs/RESEARCH_MODULE.md).

Authorized local PDF/DOCX/EPUB files can be added to the same project and searched for
page-, paragraph-, or EPUB-spine-located evidence without a network call:

```powershell
python -m tt_agent research add-document paper.pdf --project output/my-research
python -m tt_agent research add-document methods.epub --project output/my-research
python -m tt_agent research reading-status --project output/my-research
python -m tt_agent research search-evidence "How is logical fidelity measured?" `
  --project output/my-research --limit 12
```

Every source, chunk file, and evidence excerpt is hash-verified. EPUB import follows the
package spine and refuses encrypted reading content; its internal locations are not stable
print page numbers. Image-only PDF
pages and layout-sensitive figures, equations, or tables remain explicit visual
review items; lexical evidence candidates are not presented as proven claims.

Selected evidence excerpts can be sent to a model only through a second, independent
approval. Preparation remains local and binds the exact excerpts, candidate file,
provider, endpoint, model, question, and evidence IDs:

```powershell
python -m tt_agent research synthesis-prepare --project output/my-research `
  --evidence EVIDENCE_SEARCH_ID --provider openai --model YOUR_MODEL_ID
python -m tt_agent research synthesis-approve --project output/my-research `
  --request REQUEST_ID
python -m tt_agent research synthesis-run --project output/my-research `
  --request REQUEST_ID
python -m tt_agent research synthesis-review --project output/my-research `
  --request REQUEST_ID --accept --note "Checked against the source"
```

The gateway rejects unknown evidence IDs and always leaves a successful draft waiting
for human review. It records generated/reviewed hashes and whether the draft was edited;
valid citations still do not prove that the model interpreted the evidence correctly.

## Language candidate review

Typo and terminology review is a separate local workflow. It reports conservative
fixed-phrase candidates, duplicate punctuation, and variants explicitly declared in
a user glossary. Nothing is changed until every candidate is accepted, rejected, or
marked for manual handling:

```powershell
python -m tt_agent language prepare paper.docx `
  --project output/my-language-review --glossary glossary.json
python -m tt_agent language decide --project output/my-language-review `
  --candidate CANDIDATE_ID --accept --note "Checked in context"
python -m tt_agent language apply --project output/my-language-review
```

Only candidates contained in one plain-text Word run are auto-repairable. Cross-run
text and runs containing fields, drawings, tabs, or other objects remain manual. The
new DOCX is reopened and checked against a non-text OOXML structure signature; the
source hash and all decisions are retained in `language-audit.json`. See
[`docs/LANGUAGE_REVIEW.md`](docs/LANGUAGE_REVIEW.md).

Grammar, clarity, and local logic checks use an optional paragraph-scoped model
request. The user must select exact paragraph keys; preparation is local, approval
binds content plus provider/endpoint/model, and completed suggestions still enter the
normal candidate review instead of editing DOCX directly:

```powershell
python -m tt_agent language paragraphs --project output/my-language-review
python -m tt_agent language model-prepare --project output/my-language-review `
  --paragraph body-p12 --provider openai --model YOUR_MODEL_ID
python -m tt_agent language model-approve --project output/my-language-review `
  --request REQUEST_ID
python -m tt_agent language model-run --project output/my-language-review `
  --request REQUEST_ID
python -m tt_agent language model-import --project output/my-language-review `
  --request REQUEST_ID
```

Unselected paragraphs, full documents, and API keys are excluded. Suggestions must
quote a unique exact source substring, cannot overlap, and remain subject to the same
per-candidate authorization and OOXML preservation checks.

## Agent workflow

The `agent` command adds a persistent human-in-the-loop workflow over the core
tools. It analyzes the document, creates a staged plan, pauses for risky or
uncertain decisions, resumes from `session.json`, verifies every stage, and
stores confirmed rule packs in a local private memory.

Compiler conflicts become field-level choice questions with source excerpts.
Missing table header counts, three-line-table widths, and exact table-content font sizes become validated numeric
questions; values that DOCX cannot represent exactly are rejected instead of rounded silently.
After the choices are resolved, the Agent writes the selected values back to the
active rule pack and generates a paper-content-free DOCX template preview.

```powershell
python -m tt_agent agent start paper.docx `
  --rules examples/rules/basic-thesis.json `
  --project output/my-paper `
  --pdf

python -m tt_agent agent status --project output/my-paper
python -m tt_agent agent answer --project output/my-paper --question confirm-rule-pack --value yes
python -m tt_agent agent answer --project output/my-paper --question apply-formatting --value yes
python -m tt_agent agent answer --project output/my-paper --question apply-character-changes --value no
python -m tt_agent agent run --project output/my-paper
```

`agent run` keeps the original one-click batch path. For an inspectable iteration,
run exactly one category, open the `stage_review.output_document` reported by
`agent status`, and explicitly accept or reject it before continuing:

```powershell
python -m tt_agent agent next-stage --project output/my-paper
python -m tt_agent agent status --project output/my-paper
python -m tt_agent agent review-stage --project output/my-paper --accept

# A rejected draft remains in the project audit trail and the session rolls back
# to that stage's input document.
python -m tt_agent agent review-stage --project output/my-paper `
  --reject --note "公式位置需要重新核对"
```

The interactive path never advances while a stage is in `stage_review`. Accepting
a stage re-runs that category's audit, records generation/review SHA-256 values,
and detects manual edits. Rejected or failed attempts use distinct filenames and
remain in the audit trail. Every intermediate DOCX, input/output path, decision,
note, and verification result is persisted in `session.json`.

Every executed stage also writes a sibling `.audit.json`. It contains no paper
text: it records input/output SHA-256, text SHA-256 and character counts, the
structure-aware content fingerprint, before/resolved/remaining/introduced issue
sets, source-integrity checks, and the later review decision. Pure formatting
stages must preserve the content fingerprint; authorized character, equation
layout, and structure stages state their broader content policy explicitly.

### Reusable private rule memory

Only a successfully completed Agent project promotes its confirmed rule pack to
the local private memory. The index contains rule metadata and hashes, never paper
content. Entries are searchable and each revision has a stable
`id@version#sha-prefix` selector:

```powershell
python -m tt_agent memory list --root local-data/rule-packs
python -m tt_agent memory search thesis --root local-data/rule-packs
python -m tt_agent memory show basic-thesis@1.0.0#0123abcd `
  --root local-data/rule-packs

python -m tt_agent agent start next-paper.docx `
  --memory local-data/rule-packs `
  --memory-rule basic-thesis@1.0.0#0123abcd `
  --project output/next-paper
```

Before reuse, the Agent rejects missing files, paths outside the private memory
root, invalid rule packs, and SHA-256 mismatches. Reusing a rule still creates a
new project and requires the normal confirmation workflow.

Use `--reference known-good.docx` instead of `--rules` to let the Agent extract
a draft rule pack first. Draft rules always require confirmation before use.

When a DOCX template and written requirements jointly control the delivery, pass both:

```powershell
python -m tt_agent agent start paper.docx `
  --reference course-template.docx `
  --requirements-overlay report-format-requirements.pdf `
  --project output/my-paper
```

Conflicting fields become explicit choices. After generation, reference-based projects
remain in `final_review`; inspect the actual Word/WPS or PDF rendering before recording:

```powershell
python -m tt_agent agent review-final --project output/my-paper --accept `
  --note "Checked cover, page breaks, tables, and page numbers in Word."
```

Rejected or unreviewed reference rules are not promoted to private rule memory.

The Agent can also compile common formatting language from TXT, Markdown, DOCX,
or PDF requirement files:

```powershell
python -m tt_agent compile-requirements examples/requirements/sample-thesis.txt `
  --output output/requirements/compiled-rules.json `
  --report output/requirements/compilation-report.json

python -m tt_agent agent start paper.docx `
  --requirements examples/requirements/sample-thesis.txt `
  --project output/my-paper
```

Every compiled field includes its source location and excerpt. Conflicting values
are left unset and reported; the Agent asks whether to continue with only the
non-conflicting rules.

## Authorized model gateway

External model access is disabled by default. Preparing a request only creates a
local preview; it does not perform a network call:

```powershell
python -m tt_agent model prepare requirements.pdf `
  --project output/my-paper `
  --provider openai `
  --model YOUR_MODEL_ID

python -m tt_agent model status --project output/my-paper --request REQUEST_ID
python -m tt_agent model approve --project output/my-paper --request REQUEST_ID
$env:OPENAI_API_KEY = "..."
python -m tt_agent model run --project output/my-paper --request REQUEST_ID
```

Approval is bound to the exact SHA-256 of `input.txt` and is valid for one
execution. Any content change invalidates it. API keys are read only from the
named environment variable and are never written to request or session files.
For a local Responses-compatible endpoint, use `--provider responses-compatible`
with an explicit `--endpoint`; plain HTTP is accepted only on localhost.

This is a deterministic workflow Agent with an offline compiler and separately
authorized model gateways. When a default model is configured, free-form conversation
can be sent only after a hash-bound preview and one-time approval. The model returns a
strictly structured clarification or allowlisted tool proposal; Python validates the
workspace state and requires a separate tool confirmation. OCR and unrestricted
paper-content upload are not enabled.

## Quick start

Use Python 3.11+ with `python -m pip install -e .` from the checkout.

```powershell
python -m tt_agent --help
python -m tt_agent learn reference.docx --output rules.json
python -m tt_agent inspect paper.docx --rules rules.json --report audit.json
python -m tt_agent fix paper.docx --rules rules.json --output paper.fixed.docx --report audit.fixed.json
python -m tt_agent fix paper.docx --rules rules.json --output paper.fixed.docx --report audit.fixed.json --fix-characters
python -m tt_agent fix paper.docx --rules rules.json --output paper.fixed.docx --report audit.fixed.json --fix-structure-numbering
python -m tt_agent fix paper.docx --rules rules.json --output paper.fixed.docx --report audit.fixed.json --fix-equation-layout
python -m tt_agent export-pdf paper.fixed.docx --output paper.fixed.pdf
```

Create non-private demo documents and run the full local flow:

```powershell
python examples/create_demo.py
python -m tt_agent inspect outputs/demo/paper-with-errors.docx --rules examples/rules/basic-thesis.json --report outputs/demo/audit.json
python -m tt_agent fix outputs/demo/paper-with-errors.docx --rules examples/rules/basic-thesis.json --output outputs/demo/paper-fixed.docx --report outputs/demo/fix-report.json --fix-characters --pdf outputs/demo/paper-fixed.pdf
```

Create a structure-specific demo with two figures, a table, an OMML equation,
three injected numbering errors, before/after audits, and a paused Agent project:

```powershell
python examples/create_structure_demo.py --output output/my-structure-demo
python examples/create_chapter_numbering_demo.py --output output/my-chapter-demo
python examples/create_three_line_table_demo.py --output output/my-table-demo
python examples/create_equation_layout_demo.py --output output/my-equation-demo
python examples/create_table_pagination_demo.py --output output/my-pagination-demo
python examples/create_paragraph_pagination_demo.py --output output/my-paragraph-pagination-demo
python examples/create_header_footer_demo.py --output output/my-header-footer-demo
python examples/create_figure_layout_demo.py --output output/my-figure-layout-demo
python examples/create_table_content_demo.py --output output/my-table-content-demo
python examples/create_table_geometry_demo.py --output output/my-table-geometry-demo
```

Run the automated test suite:

```powershell
python -m pip install -e ".[test]"
python -m unittest discover -s tests -v
```

## Safety model

- Source documents are never overwritten.
- The format engine does not make network requests. Literature search and model
  assistance use separate, one-time, hash-bound approvals before any outbound call.
- Fixes operate on formatting only by default; supported character changes require
  the explicit `--fix-characters` option.
- Existing figure/table/equation number tokens require the independent
  `--fix-structure-numbering` authorization; captions are never invented or moved.
- Replacing equation-number whitespace with center/right tab stops requires the independent
  `--fix-equation-layout` authorization and never changes formula or number characters.
- Every issue records its location, expected value, actual value, and whether it
  can be repaired automatically.
- A semantic content fingerprint protects ordinary text, OMML formula text, field
  instructions, paragraph/table structure, drawings, and embedded image bytes
  before formatting and again after save/reopen.
- Three-line table repair changes only border properties. Exact widths must be between
  0.25 and 12 points in DOCX's 0.125-point increments.
- Table pagination repair changes only row/header and paragraph pagination properties;
  a repeated-header rule requires an explicit header-row count.
- Table-content repair changes only table/cell alignment and text-run formatting. It deduplicates
  merged cells by their underlying XML element and requires an explicit header-row count before
  applying header/body overrides.
- Table-geometry repair synchronizes `tblW`, `tblGrid`, and every spanned cell width. Exact widths
  imply fixed layout; malformed grids and column-count mismatches remain manual-review items.
- Paragraph pagination repair changes only native paragraph properties and never inserts
  manual page-break characters into the paper text.
- Header/footer repair never invents or moves PAGE fields. Missing fields and wrong
  header/footer containers remain explicit manual-review items.
- Figure layout repair changes only the extent of a single inline picture and its paragraph
  alignment. Floating objects, legacy pictures, same-paragraph composites, charts, and mixed
  text/picture paragraphs remain explicit manual-review items.
- PDF export uses a local Microsoft Word or WPS Writer installation and does not upload files.

## Project layout

```text
tt_agent/              Core library and command-line entry point
frontend/              React Agent workspace source and locked npm dependencies
examples/rules/        Example reusable rule packs
tests/                 End-to-end engine tests
docs/                  Product and architecture decisions
scripts/               Reproducible MVP, WebView2 packaging, and UI acceptance tools
benchmarks/            Annotated benchmark manifests and private-corpus workflow
local-data/            Private local rule memory (ignored by version control)
```

The final MVP acceptance record is in [`docs/MVP_ACCEPTANCE.md`](docs/MVP_ACCEPTANCE.md).
The complete local workflow can be rechecked with `scripts/verify_mvp.py`.

## MVP boundary

The formatting MVP handles common deterministic formatting, adjacent caption placement,
continuous Arabic numbering, Arabic chapter-scoped numbering, precise three-line
table borders, explicit repeated table headers, row split control, caption keep-with-next,
heading/body pagination controls, section-aware header/footer and existing page-number fields,
inline-picture geometry, table content/geometry, and inline OMML equation center/right layout.
Chinese-numeral chapter parsing, caption movement or generation, block `oMathPara` layout,
whole-table keep-together, PAGE-field insertion/movement, other fields, cross-references,
reference styles, OCR, and Word/WPS in-editor sidebars remain outside this MVP.

---

No standard license is declared here. Please contact the maintainer before redistribution or commercial use.
