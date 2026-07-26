from __future__ import annotations

import argparse
import base64
import json
import sys
from io import BytesIO
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from docx import Document
from docx.oxml import OxmlElement
from docx.shared import Inches

from tt_agent.engine import DocxFormatEngine
from tt_agent.models import FormatRulePack
from tt_agent.rules import load_rule_pack, save_rule_pack
from tt_agent.template_catalog import TemplateCatalog


PNG_1X1 = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
)


def main() -> None:
    parser = argparse.ArgumentParser(description="Create an IEEE TQE structure demo")
    parser.add_argument(
        "--output",
        type=Path,
        default=ROOT / "output" / "ieee-tqe-structure-demo",
    )
    args = parser.parse_args()
    output = args.output.resolve()
    if output.exists():
        raise FileExistsError(f"Demo output already exists: {output}")
    output.mkdir(parents=True)

    source = output / "ieee-tqe-structure-errors.docx"
    fixed = output / "ieee-tqe-structure-fixed.docx"
    rules_path = output / "ieee-tqe-v4.partial.json"
    report_path = output / "audit.json"
    _create_document(source)
    rules = _rules()
    save_rule_pack(rules, rules_path)
    before, after = DocxFormatEngine().fix(
        source,
        fixed,
        rules,
        categories={"structure", "equation_layout"},
        allow_structure_changes=True,
        allow_equation_layout_changes=True,
    )
    report_path.write_text(
        json.dumps(
            {"before": before.to_dict(), "after": after.to_dict()},
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    print(f"source={source}")
    print(f"fixed={fixed}")
    print(f"issues={before.issue_count}->{after.issue_count}")


def _rules() -> FormatRulePack:
    path = TemplateCatalog().rule_pack_path("ieee-tqe-v4")
    return load_rule_pack(path)


def _create_document(path: Path) -> None:
    document = Document()
    document.add_paragraph("IEEE TQE deterministic structure demo", style="Title")

    figure = document.add_paragraph()
    figure.add_run().add_picture(BytesIO(PNG_1X1), width=Inches(3.5))
    document.add_paragraph("FIGURE 3. Quantum response sample", style="Caption")

    document.add_paragraph("TABLE IV. Measurement summary", style="Caption")
    table = document.add_table(rows=2, cols=2)
    table.cell(0, 0).text = "Metric"
    table.cell(0, 1).text = "Value"
    table.cell(1, 0).text = "Fidelity"
    table.cell(1, 1).text = "0.98"

    equation = document.add_paragraph()
    math = OxmlElement("m:oMath")
    math_run = OxmlElement("m:r")
    math_text = OxmlElement("m:t")
    math_text.text = "F = |<psi|phi>|^2"
    math_run.append(math_text)
    math.append(math_run)
    equation._p.append(math)
    equation.add_run("    (7)")
    document.save(path)


if __name__ == "__main__":
    main()
