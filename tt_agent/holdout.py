from __future__ import annotations

import hashlib
import json
import re
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from docx import Document

from .rules import load_rule_pack


HOLDOUT_SCHEMA_VERSION = "1.0"
SUPPORTED_CATEGORIES = {
    "page",
    "header_footer",
    "paragraph",
    "figure_layout",
    "typography",
    "table",
    "table_content",
    "table_geometry",
    "table_pagination",
    "structure",
    "equation_layout",
    "character",
}
LOCATION_FIELDS = {
    "paragraph_index",
    "run_index",
    "section_index",
    "table_index",
    "row_index",
    "cell_index",
    "figure_index",
    "block_index",
}
PRIMARY_LOCATION_FIELDS = {
    "paragraph_index",
    "section_index",
    "table_index",
    "figure_index",
    "block_index",
}


class HoldoutAnnotationManager:
    """Create and freeze local, text-free holdout annotations."""

    STATE_NAME = "holdout.json"
    MAP_NAME = "document-map.json"

    def initialize(
        self,
        source_path: str | Path,
        rules_path: str | Path,
        workspace_path: str | Path,
        *,
        case_id: str,
        label: str,
        categories: list[str],
        claim_boundary: str,
    ) -> dict[str, Any]:
        source = Path(source_path).expanduser().resolve()
        rules_file = Path(rules_path).expanduser().resolve()
        workspace = Path(workspace_path).expanduser().resolve()
        if not source.is_file() or source.suffix.lower() != ".docx":
            raise ValueError("留出集源文件必须是现有 DOCX")
        if not rules_file.is_file() or rules_file.suffix.lower() != ".json":
            raise ValueError("留出集规则必须是现有 JSON 文件")
        rules = load_rule_pack(rules_file)
        normalized_id = _case_id(case_id)
        normalized_categories = _categories(categories)
        if workspace.exists() and any(workspace.iterdir()):
            raise FileExistsError(f"留出集标注目录必须为空：{workspace}")
        workspace.mkdir(parents=True, exist_ok=True)

        document_map = _document_map(source)
        now = _utc_now()
        state = {
            "schema_version": HOLDOUT_SCHEMA_VERSION,
            "kind": "independent_holdout_annotation",
            "id": normalized_id,
            "label": label.strip(),
            "status": "draft",
            "created_at": now,
            "updated_at": now,
            "claim_boundary": claim_boundary.strip(),
            "content_policy": "preserve",
            "categories": normalized_categories,
            "source": {
                "path": str(source),
                "sha256": _sha256(source),
                "size_bytes": source.stat().st_size,
            },
            "rules": {
                "path": str(rules_file),
                "sha256": _sha256(rules_file),
                "rule_pack_id": rules.id,
                "rule_pack_version": rules.version,
            },
            "document_map": {
                "path": str(workspace / self.MAP_NAME),
                "sha256": "",
            },
            "annotations": [],
        }
        if not state["label"]:
            raise ValueError("留出集案例名称不能为空")
        if not state["claim_boundary"]:
            raise ValueError("留出集结论边界不能为空")
        map_path = workspace / self.MAP_NAME
        _write_json(map_path, document_map)
        state["document_map"]["sha256"] = _sha256(map_path)
        _write_json(workspace / self.STATE_NAME, state)
        (workspace / "README.txt").write_text(
            "该目录只保存本地文件路径、哈希、无正文文档地图和人工问题标注。\n"
            "先使用 holdout add 逐项标注，再使用 holdout freeze 冻结；冻结后不可修改。\n",
            encoding="utf-8",
        )
        return self.status(workspace)

    def add_annotation(
        self,
        workspace_path: str | Path,
        *,
        code: str,
        category: str,
        expected_outcome: str,
        location: dict[str, int],
        note: str = "",
    ) -> dict[str, Any]:
        workspace, state = self._load_draft(workspace_path)
        normalized_code = code.strip()
        if not re.fullmatch(r"[a-z][a-z0-9_.-]+", normalized_code):
            raise ValueError("问题代码格式无效")
        if category not in state["categories"]:
            raise ValueError(f"问题类别未在本案例范围内：{category}")
        if expected_outcome not in {"fixed", "manual"}:
            raise ValueError("预期结果必须是 fixed 或 manual")
        normalized_location = _location(location)
        document_map = self._load_document_map(workspace, state)
        _validate_location(normalized_location, document_map)
        signature = (normalized_code, json.dumps(normalized_location, sort_keys=True))
        existing = {
            (item["code"], json.dumps(item["location"], sort_keys=True))
            for item in state["annotations"]
        }
        if signature in existing:
            raise ValueError("同一位置已存在相同问题代码")
        next_number = len(state["annotations"]) + 1
        state["annotations"].append(
            {
                "id": f"issue-{next_number:04d}",
                "code": normalized_code,
                "category": category,
                "location": normalized_location,
                "expected_outcome": expected_outcome,
                "note": note.strip(),
            }
        )
        state["updated_at"] = _utc_now()
        _write_json(workspace / self.STATE_NAME, state)
        return self.status(workspace)

    def remove_annotation(
        self, workspace_path: str | Path, annotation_id: str
    ) -> dict[str, Any]:
        workspace, state = self._load_draft(workspace_path)
        remaining = [
            item for item in state["annotations"] if item["id"] != annotation_id
        ]
        if len(remaining) == len(state["annotations"]):
            raise KeyError(f"标注不存在：{annotation_id}")
        state["annotations"] = remaining
        state["updated_at"] = _utc_now()
        _write_json(workspace / self.STATE_NAME, state)
        return self.status(workspace)

    def freeze(
        self,
        workspace_path: str | Path,
        manifest_path: str | Path,
        *,
        confirm_clean: bool = False,
    ) -> dict[str, Any]:
        workspace, state = self._load(workspace_path)
        if state["status"] not in {"draft", "frozen"}:
            raise ValueError(f"不支持的标注状态：{state['status']}")
        self._verify_bound_files(workspace, state)
        if not state["annotations"] and not confirm_clean:
            raise ValueError("零问题案例必须显式使用 confirm_clean 冻结")
        for annotation in state["annotations"]:
            self._validate_annotation(annotation, state)

        destination = Path(manifest_path).expanduser().resolve()
        if destination.exists():
            raise FileExistsError(f"留出集清单已存在：{destination}")
        destination.parent.mkdir(parents=True, exist_ok=True)
        if state["status"] == "draft":
            state["status"] = "frozen"
            state["frozen_at"] = _utc_now()
            state["updated_at"] = state["frozen_at"]
            _write_json(workspace / self.STATE_NAME, state)
        state_path = workspace / self.STATE_NAME
        annotation_sha256 = _sha256(state_path)
        expected_issues = [
            _manifest_annotation(item) for item in state["annotations"]
        ]
        residual_issues = [
            _manifest_annotation(item)
            for item in state["annotations"]
            if item["expected_outcome"] == "manual"
        ]
        expected_codes = Counter(item["code"] for item in expected_issues)
        expected_categories = Counter(item["category"] for item in expected_issues)
        payload = {
            "schema_version": "1.0",
            "id": f"{state['id']}-holdout",
            "name": f"{state['label']} 独立留出集",
            "corpus_class": "independent_holdout",
            "claim_boundary": state["claim_boundary"],
            "cases": [
                {
                    "id": state["id"],
                    "label": state["label"],
                    "source": state["source"]["path"],
                    "rules": state["rules"]["path"],
                    "source_sha256": state["source"]["sha256"],
                    "rules_sha256": state["rules"]["sha256"],
                    "annotation_file": str(state_path),
                    "annotation_sha256": annotation_sha256,
                    "categories": state["categories"],
                    "content_policy": state["content_policy"],
                    "expected_issue_codes": dict(sorted(expected_codes.items())),
                    "expected_categories": dict(
                        sorted(expected_categories.items())
                    ),
                    "expected_issues": expected_issues,
                    "expected_residual_issues": residual_issues,
                    "expected_final_issue_count": len(residual_issues),
                }
            ],
        }
        _write_json(destination, payload)
        return {
            "status": "frozen",
            "workspace": str(workspace),
            "manifest": str(destination),
            "annotation_sha256": annotation_sha256,
            "issue_count": len(expected_issues),
            "manual_residual_count": len(residual_issues),
        }

    def status(self, workspace_path: str | Path) -> dict[str, Any]:
        workspace, state = self._load(workspace_path)
        verification = self._verification(workspace, state)
        return {
            "schema_version": HOLDOUT_SCHEMA_VERSION,
            "id": state["id"],
            "label": state["label"],
            "status": state["status"],
            "workspace": str(workspace),
            "categories": state["categories"],
            "annotation_count": len(state["annotations"]),
            "fixed_count": sum(
                item["expected_outcome"] == "fixed"
                for item in state["annotations"]
            ),
            "manual_count": sum(
                item["expected_outcome"] == "manual"
                for item in state["annotations"]
            ),
            "verification": verification,
            "state_file": str(workspace / self.STATE_NAME),
            "document_map": state["document_map"]["path"],
        }

    def combine(
        self,
        manifest_paths: list[str | Path],
        output_path: str | Path,
        *,
        suite_id: str,
        name: str,
        claim_boundary: str,
    ) -> dict[str, Any]:
        if not manifest_paths:
            raise ValueError("至少需要一个已冻结的单案例清单")
        destination = Path(output_path).expanduser().resolve()
        if destination.exists():
            raise FileExistsError(f"留出集清单已存在：{destination}")
        cases: list[dict[str, Any]] = []
        seen_ids: set[str] = set()
        for value in manifest_paths:
            source_manifest = Path(value).expanduser().resolve()
            payload = json.loads(source_manifest.read_text(encoding="utf-8"))
            if (
                payload.get("schema_version") != "1.0"
                or payload.get("corpus_class") != "independent_holdout"
                or len(payload.get("cases", [])) != 1
            ):
                raise ValueError(f"不是单案例独立留出清单：{source_manifest}")
            case = payload["cases"][0]
            verify_frozen_annotation(case, source_manifest.parent)
            if case["id"] in seen_ids:
                raise ValueError(f"留出集案例 ID 重复：{case['id']}")
            seen_ids.add(case["id"])
            cases.append(case)
        normalized_id = _case_id(suite_id)
        if not name.strip() or not claim_boundary.strip():
            raise ValueError("留出集名称和结论边界不能为空")
        combined = {
            "schema_version": "1.0",
            "id": normalized_id,
            "name": name.strip(),
            "corpus_class": "independent_holdout",
            "claim_boundary": claim_boundary.strip(),
            "cases": cases,
        }
        destination.parent.mkdir(parents=True, exist_ok=True)
        _write_json(destination, combined)
        return {
            "status": "combined",
            "manifest": str(destination),
            "case_count": len(cases),
            "case_ids": sorted(seen_ids),
        }

    def _load_draft(
        self, workspace_path: str | Path
    ) -> tuple[Path, dict[str, Any]]:
        workspace, state = self._load(workspace_path)
        if state["status"] != "draft":
            raise ValueError("冻结后的留出集标注不可修改")
        self._verify_bound_files(workspace, state)
        return workspace, state

    def _load(
        self, workspace_path: str | Path
    ) -> tuple[Path, dict[str, Any]]:
        workspace = Path(workspace_path).expanduser().resolve()
        state_path = workspace / self.STATE_NAME
        if not state_path.is_file():
            raise FileNotFoundError(f"留出集标注状态不存在：{state_path}")
        state = json.loads(state_path.read_text(encoding="utf-8"))
        if (
            state.get("schema_version") != HOLDOUT_SCHEMA_VERSION
            or state.get("kind") != "independent_holdout_annotation"
        ):
            raise ValueError("不支持的留出集标注格式")
        return workspace, state

    def _load_document_map(
        self, workspace: Path, state: dict[str, Any]
    ) -> dict[str, Any]:
        path = Path(state["document_map"]["path"]).resolve()
        if path != (workspace / self.MAP_NAME).resolve():
            raise ValueError("文档地图路径与标注工作区不一致")
        if _sha256(path) != state["document_map"]["sha256"]:
            raise ValueError("文档地图哈希不匹配")
        return json.loads(path.read_text(encoding="utf-8"))

    def _verify_bound_files(
        self, workspace: Path, state: dict[str, Any]
    ) -> None:
        verification = self._verification(workspace, state)
        failed = [name for name, passed in verification.items() if not passed]
        if failed:
            raise ValueError("留出集绑定校验失败：" + ", ".join(failed))

    def _verification(
        self, workspace: Path, state: dict[str, Any]
    ) -> dict[str, bool]:
        source = Path(state["source"]["path"])
        rules = Path(state["rules"]["path"])
        map_path = Path(state["document_map"]["path"])
        return {
            "source_exists": source.is_file(),
            "source_sha256": source.is_file()
            and _sha256(source) == state["source"]["sha256"],
            "rules_exists": rules.is_file(),
            "rules_sha256": rules.is_file()
            and _sha256(rules) == state["rules"]["sha256"],
            "document_map_path": map_path.resolve()
            == (workspace / self.MAP_NAME).resolve(),
            "document_map_sha256": map_path.is_file()
            and _sha256(map_path) == state["document_map"]["sha256"],
        }

    @staticmethod
    def _validate_annotation(
        annotation: dict[str, Any], state: dict[str, Any]
    ) -> None:
        required = {
            "id",
            "code",
            "category",
            "location",
            "expected_outcome",
            "note",
        }
        if required - annotation.keys():
            raise ValueError(f"问题标注字段不完整：{annotation.get('id')}")
        if annotation["category"] not in state["categories"]:
            raise ValueError(f"问题标注类别超出范围：{annotation['id']}")
        if annotation["expected_outcome"] not in {"fixed", "manual"}:
            raise ValueError(f"问题标注预期结果无效：{annotation['id']}")
        _location(annotation["location"])


def verify_frozen_annotation(
    case: dict[str, Any], manifest_dir: Path
) -> dict[str, Any]:
    annotation_path = _manifest_path(manifest_dir, case["annotation_file"])
    if not annotation_path.is_file():
        raise FileNotFoundError(f"冻结标注文件不存在：{annotation_path}")
    if _sha256(annotation_path) != case["annotation_sha256"]:
        raise ValueError("冻结标注文件 SHA-256 不匹配")
    state = json.loads(annotation_path.read_text(encoding="utf-8"))
    if (
        state.get("schema_version") != HOLDOUT_SCHEMA_VERSION
        or state.get("kind") != "independent_holdout_annotation"
        or state.get("status") != "frozen"
    ):
        raise ValueError("独立留出集必须绑定 frozen 标注文件")
    source = _manifest_path(manifest_dir, case["source"])
    rules = _manifest_path(manifest_dir, case["rules"])
    for path, expected, label in (
        (source, case["source_sha256"], "源 DOCX"),
        (rules, case["rules_sha256"], "规则包"),
    ):
        if not path.is_file() or _sha256(path) != expected:
            raise ValueError(f"{label} SHA-256 不匹配")
    if state["source"]["sha256"] != case["source_sha256"]:
        raise ValueError("冻结标注与清单的源 DOCX 哈希不一致")
    if state["rules"]["sha256"] != case["rules_sha256"]:
        raise ValueError("冻结标注与清单的规则包哈希不一致")
    if (
        state.get("content_policy") != "preserve"
        or case.get("content_policy") != state["content_policy"]
    ):
        raise ValueError("留出协议 v1 只允许 preserve 内容策略")
    expected = [_manifest_annotation(item) for item in state["annotations"]]
    if expected != case["expected_issues"]:
        raise ValueError("冻结标注与清单的问题级标注不一致")
    residual = [
        _manifest_annotation(item)
        for item in state["annotations"]
        if item["expected_outcome"] == "manual"
    ]
    if residual != case["expected_residual_issues"]:
        raise ValueError("冻结标注与清单的残留标注不一致")
    return state


def _document_map(source: Path) -> dict[str, Any]:
    document = Document(source)
    paragraphs = []
    figure_count = 0
    for index, paragraph in enumerate(document.paragraphs):
        text = paragraph.text
        drawings = len(paragraph._p.xpath(".//w:drawing | .//w:pict"))
        figure_count += drawings
        paragraphs.append(
            {
                "paragraph_index": index,
                "number": index + 1,
                "style": paragraph.style.name,
                "character_count": len(text),
                "text_sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(),
                "run_count": len(paragraph.runs),
                "has_math": bool(
                    paragraph._p.xpath(".//m:oMath | .//m:oMathPara")
                ),
                "drawing_count": drawings,
            }
        )
    tables = [
        {
            "table_index": index,
            "number": index + 1,
            "row_count": len(table.rows),
            "column_count": len(table.columns),
        }
        for index, table in enumerate(document.tables)
    ]
    block_count = len(
        document.element.body.xpath("./w:p | ./w:tbl")
    )
    return {
        "schema_version": HOLDOUT_SCHEMA_VERSION,
        "privacy": "No document text is stored; only counts, styles, and SHA-256 values.",
        "source_sha256": _sha256(source),
        "section_count": len(document.sections),
        "paragraph_count": len(paragraphs),
        "table_count": len(tables),
        "figure_count": figure_count,
        "block_count": block_count,
        "paragraphs": paragraphs,
        "tables": tables,
    }


def _validate_location(location: dict[str, int], document_map: dict[str, Any]) -> None:
    limits = {
        "paragraph_index": document_map["paragraph_count"],
        "section_index": document_map["section_count"],
        "table_index": document_map["table_count"],
        "figure_index": document_map["figure_count"],
        "block_index": document_map["block_count"],
    }
    for field, limit in limits.items():
        if field in location and location[field] >= limit:
            raise ValueError(f"{field} 超出文档地图范围")
    if "run_index" in location:
        paragraph_index = location.get("paragraph_index")
        if paragraph_index is None:
            raise ValueError("run_index 必须与 paragraph_index 同时提供")
        run_count = document_map["paragraphs"][paragraph_index]["run_count"]
        if location["run_index"] >= run_count:
            raise ValueError("run_index 超出段落范围")
    if "row_index" in location or "cell_index" in location:
        table_index = location.get("table_index")
        if table_index is None:
            raise ValueError("row_index/cell_index 必须与 table_index 同时提供")
        table = document_map["tables"][table_index]
        if location.get("row_index", 0) >= table["row_count"]:
            raise ValueError("row_index 超出表格范围")
        if location.get("cell_index", 0) >= table["column_count"]:
            raise ValueError("cell_index 超出表格范围")


def _location(values: dict[str, Any]) -> dict[str, int]:
    unknown = set(values) - LOCATION_FIELDS
    if unknown:
        raise ValueError("不支持的位置字段：" + ", ".join(sorted(unknown)))
    normalized: dict[str, int] = {}
    for field, value in values.items():
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            raise ValueError(f"{field} 必须是从 0 开始的非负整数")
        normalized[field] = value
    if not PRIMARY_LOCATION_FIELDS & normalized.keys():
        raise ValueError("每个问题必须提供至少一个主要文档位置")
    return dict(sorted(normalized.items()))


def _manifest_annotation(annotation: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": annotation["id"],
        "code": annotation["code"],
        "category": annotation["category"],
        "location": dict(sorted(annotation["location"].items())),
    }


def _categories(values: list[str]) -> list[str]:
    normalized = sorted(set(value.strip() for value in values if value.strip()))
    if not normalized:
        raise ValueError("留出集至少需要一个检查类别")
    unknown = set(normalized) - SUPPORTED_CATEGORIES
    if unknown:
        raise ValueError("不支持的检查类别：" + ", ".join(sorted(unknown)))
    return normalized


def _case_id(value: str) -> str:
    normalized = value.strip().lower()
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{1,63}", normalized):
        raise ValueError("案例 ID 必须是 2-64 位小写字母、数字或连字符")
    return normalized


def _manifest_path(manifest_dir: Path, value: str) -> Path:
    path = Path(value).expanduser()
    return path.resolve() if path.is_absolute() else (manifest_dir / path).resolve()


def _write_json(path: Path, payload: dict[str, Any]) -> None:
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    temporary.replace(path)


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()
