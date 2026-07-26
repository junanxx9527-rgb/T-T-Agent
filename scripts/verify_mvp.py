from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tt_agent.desktop_controller import DesktopController


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def main() -> int:
    parser = argparse.ArgumentParser(description="Run the complete local MVP acceptance flow")
    parser.add_argument("document", type=Path)
    parser.add_argument("rules", type=Path)
    parser.add_argument("project", type=Path)
    parser.add_argument("--memory-dir", type=Path, default=ROOT / "local-data" / "rule-packs")
    parser.add_argument("--pdf", action="store_true")
    args = parser.parse_args()

    document = args.document.resolve()
    project = args.project.resolve()
    original_hash = file_sha256(document)
    controller = DesktopController()
    if (project / "session.json").is_file():
        session = controller.load_project(project)
    else:
        session = controller.create_project(
            document,
            project,
            source_kind="rules",
            source_path=args.rules.resolve(),
            export_pdf=args.pdf,
            memory_dir=args.memory_dir.resolve(),
        )

        for question in list(session.pending_questions):
            if question.kind != "confirmation":
                raise RuntimeError(f"验收样例包含不能自动决定的问题：{question.prompt}")
            allowed = question.id != "apply-character-changes"
            session = controller.answer_question(project, question.id, allowed)

        if session.pending_questions:
            raise RuntimeError("仍有未回答的确认项")
    completed = (
        session
        if session.state.startswith("completed")
        else controller.run_project(project)
    )
    reloaded = controller.load_project(project)
    report = json.loads(Path(reloaded.final_report or "").read_text(encoding="utf-8"))
    issue_count = report["summary"]["issue_count"]
    source_unchanged = file_sha256(document) == original_hash
    pdf_ready = not args.pdf or bool(reloaded.final_pdf and Path(reloaded.final_pdf).is_file())
    passed = (
        completed.state == "completed"
        and reloaded.id == completed.id
        and source_unchanged
        and issue_count == 0
        and bool(reloaded.final_document and Path(reloaded.final_document).is_file())
        and pdf_ready
    )
    result = {
        "passed": passed,
        "state": reloaded.state,
        "source_unchanged": source_unchanged,
        "final_issue_count": issue_count,
        "project_reloaded": reloaded.id == completed.id,
        "final_document": reloaded.final_document,
        "final_pdf": reloaded.final_pdf,
        "final_report": reloaded.final_report,
        "template_preview": reloaded.template_preview,
    }
    output = project / "mvp-acceptance.json"
    output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
