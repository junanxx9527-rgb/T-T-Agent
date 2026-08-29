from __future__ import annotations

import argparse
import json
from pathlib import Path

from tt_agent.academic_knowledge import (
    DEFAULT_DATA_ROOT,
    AcademicKnowledgeBase,
    write_manifest,
)


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Build or verify the hash-bound academic knowledge snapshot"
    )
    parser.add_argument("--data-root", type=Path, default=DEFAULT_DATA_ROOT)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()

    if not args.check:
        write_manifest(args.data_root)
    knowledge = AcademicKnowledgeBase(args.data_root)
    print(json.dumps(knowledge.status(), ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
