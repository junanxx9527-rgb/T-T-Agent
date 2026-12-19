# /// script
# requires-python = ">=3.11"
# dependencies = ["python-docx>=1.1,<2", "pypdf>=5,<7"]
# ///
"""Generate a DOCX example or audit a supplied document in a fresh directory."""
import argparse
import hashlib
import html
import json
from pathlib import Path
import tempfile
from zipfile import BadZipFile

from tt_agent.engine import DocxFormatEngine
from tt_agent.rules import load_rule_pack

ROOT = Path(__file__).resolve().parent


def render(title, report):
    rows = []
    for issue in report["issues"]:
        positions = [f"{key[:-6]} {value + 1}" for key, value in issue.items()
                     if key.endswith("_index") and isinstance(value, int)]
        cells = [issue["code"], ", ".join(positions) or "Document",
                 issue["expected"], issue["actual"]]
        rows.append("<tr>" + "".join(f"<td>{html.escape(str(value))}</td>" for value in cells) + "</tr>")
    heading = f'<h2>{title} · {len(rows)}</h2>'
    if not rows:
        return heading + "<p>No remaining findings under this rule pack. 当前规则下无剩余问题。</p>"
    return (heading + '<div><table><thead><tr><th>Rule / 规则</th><th>Location / 位置</th>'
            '<th>Expected / 要求</th><th>Found / 实际</th></tr></thead><tbody>'
            + "".join(rows) + "</tbody></table></div>")


def run(document=None, rules=None, repair_copy=False, output=None):
    sample = document is None
    if sample != (rules is None):
        raise ValueError("Supply both a .docx and --rules, or neither for the sample.")
    if not sample and (document.suffix.lower() != ".docx" or not document.is_file()):
        raise ValueError("Choose an existing .docx file.")
    pack = load_rule_pack(ROOT / "examples/rules/basic-thesis.json" if sample else rules)
    if output is None:
        output = Path(tempfile.mkdtemp(prefix="tt-audit-", dir=Path.cwd()))
    else:
        output.mkdir(mode=0o700, parents=True, exist_ok=False)
    if sample:
        import runpy
        create = runpy.run_path(str(ROOT / "examples/create_demo.py"))["create_broken"]
        document = output / "sample.docx"
        create(document)
    original = hashlib.sha256(document.read_bytes()).hexdigest()
    engine = DocxFormatEngine()
    after = None
    if sample or repair_copy:
        before, updated = engine.fix(document, output / "repaired.docx", pack,
                                     allow_text_changes=sample)
        after = updated.to_dict()
    else:
        before = engine.inspect(document, pack)
    if hashlib.sha256(document.read_bytes()).hexdigest() != original:
        raise RuntimeError("The source changed during the run. Discard these results and check the source.")
    before = before.to_dict()
    for name, report in [("before", before), ("after", after)]:
        if report is not None:
            report["document"] = Path(report["document"]).name
            (output / (name + ".json")).write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf8")
    n = before["summary"]["issue_count"]
    result = str(n) + (f' → {after["summary"]["issue_count"]}' if after else "")
    status = ("Generated sample · 人工样例" if sample else
              "Repaired copy · 已另存副本" if after else "Inspection only · 仅检查")
    page = """<!doctype html><html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'">
<title>T-T Agent | DOCX audit</title>
<style>
body{font:17px/1.65 system-ui,sans-serif;color:#172a34;max-width:1100px;margin:auto;padding:4vw}
header{border-top:6px solid #096555;padding-top:18px}b{color:#07594a}
h1{font:700 clamp(40px,7vw,76px)/1.1 system-ui;margin:18px 0;letter-spacing:-.04em}
h2{margin:36px 0 12px;font-size:22px}div{overflow:auto}table{border-collapse:collapse;width:100%;font-size:16px}
td,th{padding:12px;text-align:left;border-bottom:1px solid #b8c7c8;vertical-align:top;overflow-wrap:anywhere}
th{background:#e5f3ef}tr:nth-child(even){background:#f6f8fa}
</style><header><b>T-T AGENT &nbsp; / &nbsp; DOCX</b>"""
    page += f"<p>{status} · {html.escape(str(pack.id))}</p><h1>{result}</h1>"
    page += ("<p>Findings · 检查项命中数<br>Source unchanged (SHA-256) · 原件摘要一致</p></header>"
             "<p>Review the rendered pages separately. Counts reflect only the selected rules. "
             "仅反映所选规则，请另行核对实际版面。报告可能含原文，请勿公开。</p>")
    if after:
        page += render("Recheck / 复检", after)
    page += render("Original / 原件", before) + "</html>"
    (output / "report.html").write_text(page, encoding="utf8")
    print("Findings:", result.replace("→", "->"))
    print("Original unchanged. Report:", output / "report.html")
    return output


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("document", nargs="?", type=Path)
    parser.add_argument("--rules", type=Path, help="JSON rule pack for a user document")
    parser.add_argument("--repair-copy", action="store_true", help="Opt in to formatting a separate copy")
    parser.add_argument("--output", type=Path, help="New directory only")
    try:
        run(**vars(parser.parse_args()))
    except (OSError, ValueError, KeyError, BadZipFile, RuntimeError) as exc:
        parser.error(str(exc))

