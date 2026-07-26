from __future__ import annotations

import argparse
import json
from pathlib import Path

from docx import Document
from docx.shared import Pt


def main() -> None:
    parser = argparse.ArgumentParser(description="Create a non-private language review demo")
    parser.add_argument(
        "--output",
        type=Path,
        default=Path("output/academic-language-demo"),
    )
    args = parser.parse_args()
    output = args.output.resolve()
    if output.exists():
        raise FileExistsError(f"Demo output already exists: {output}")
    output.mkdir(parents=True)

    document = Document()
    title = document.add_paragraph()
    title_run = title.add_run("学术语言候选审阅演示")
    title_run.bold = True
    title_run.font.size = Pt(18)
    body = document.add_paragraph()
    body_run = body.add_run(
        "本实验因该按步就班开展，，并将量子纠正统一为项目术语。"
    )
    body_run.font.size = Pt(12)
    split = document.add_paragraph()
    split.add_run("跨格式片段再接").italic = True
    split.add_run("再励完成验证。").bold = True
    table = document.add_table(rows=1, cols=2)
    table.cell(0, 0).text = "严竣条件"
    table.cell(0, 1).text = "对照组"
    source = output / "language-candidates.docx"
    document.save(source)

    glossary = output / "glossary.json"
    glossary.write_text(
        json.dumps(
            {
                "schema_version": "1.0",
                "terms": [
                    {
                        "preferred": "量子纠错",
                        "variants": ["量子纠正"],
                        "case_sensitive": True,
                    }
                ],
            },
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    print(f"document={source}")
    print(f"glossary={glossary}")


if __name__ == "__main__":
    main()
