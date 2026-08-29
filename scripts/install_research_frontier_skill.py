#!/usr/bin/env python3
"""Install the reviewed research-frontier Skill source into .agents/skills."""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
from pathlib import Path


FILES = (
    "SKILL.md",
    "agents/openai.yaml",
    "assets/agentic-ai-query-preview.example.json",
    "assets/feedback.template.json",
    "assets/record.template.json",
    "references/adaptive-lifecycle.md",
    "references/knowledge-contract.md",
    "references/source-policy.md",
    "references/workflow.md",
    "scripts/frontier_lab.py",
)


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--repo", default=str(Path(__file__).resolve().parents[1]))
    args = parser.parse_args()
    repo = Path(args.repo).resolve()
    source = repo / "skill-packages" / "build-research-frontier"
    target = repo / ".agents" / "skills" / "build-research-frontier"
    expected_parent = (repo / ".agents" / "skills").resolve()
    if target.parent.resolve() != expected_parent:
        raise SystemExit("Refusing unexpected installation target")
    missing = [name for name in FILES if not (source / name).is_file()]
    if missing:
        raise SystemExit("Missing source files: " + ", ".join(missing))
    if target.exists():
        shutil.rmtree(target)
    for name in FILES:
        destination = target / name
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source / name, destination)
    manifest = {
        "schema_version": "1.0",
        "source": str(source),
        "target": str(target),
        "files": {name: digest(target / name) for name in FILES},
    }
    (target / "install-manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    source_hashes = {name: digest(source / name) for name in FILES}
    if source_hashes != manifest["files"]:
        raise SystemExit("Post-install hash verification failed")
    print(json.dumps({"ok": True, "target": str(target), "files": len(FILES)}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
