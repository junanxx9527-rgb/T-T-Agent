from __future__ import annotations

import hashlib
import json
import math
import re
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Any, Iterable


DEFAULT_DATA_ROOT = Path(__file__).with_name("academic_knowledge_data")
SCHEMA_VERSION = "1.0"


@dataclass(frozen=True)
class KnowledgeHit:
    score: float
    matched_terms: tuple[str, ...]
    card: dict[str, Any]

    def to_dict(self, sources: dict[str, dict[str, Any]]) -> dict[str, Any]:
        payload = dict(self.card)
        payload["score"] = round(self.score, 6)
        payload["matched_terms"] = list(self.matched_terms)
        payload["sources"] = [
            _public_source(sources[source_id])
            for source_id in self.card["source_ids"]
        ]
        return payload


class AcademicKnowledgeBase:
    """Hash-verified, offline academic-supervision knowledge snapshot."""

    def __init__(self, data_root: str | Path | None = None) -> None:
        self.data_root = Path(data_root or DEFAULT_DATA_ROOT).resolve()
        self.manifest_path = self.data_root / "manifest.json"
        self.manifest = _read_json(self.manifest_path)
        self._verify_manifest()
        source_records = _read_jsonl(self.data_root / "sources.jsonl")
        source_ids = [item.get("source_id") for item in source_records]
        if None in source_ids or len(source_ids) != len(set(source_ids)):
            raise ValueError("来源 source_id 缺失或重复")
        self.sources = {item["source_id"]: item for item in source_records}
        self.cards = [
            item
            for path in sorted((self.data_root / "cards").glob("*.jsonl"))
            for item in _read_jsonl(path)
        ]
        self.scenarios = _read_jsonl(self.data_root / "evals" / "holdout.jsonl")
        self.rubric = _read_json(
            self.data_root / "evals" / "mentor_parity_rubric.json"
        )
        self._validate_records()
        self._search_documents = [self._card_search_fields(card) for card in self.cards]
        self._document_frequencies = self._build_document_frequencies()

    def status(self) -> dict[str, Any]:
        categories = Counter(card["category"] for card in self.cards)
        capabilities = sorted(
            {capability for card in self.cards for capability in card["capabilities"]}
        )
        source_tiers = Counter(
            f"tier_{source['authority_tier']}" for source in self.sources.values()
        )
        stale_sources = [
            source["source_id"]
            for source in self.sources.values()
            if _source_is_stale(source)
        ]
        return {
            "status": "ready" if not stale_sources else "refresh_due",
            "snapshot_id": self.manifest["snapshot_id"],
            "schema_version": self.manifest["schema_version"],
            "snapshot_created_at": self.manifest["created_at"],
            "manifest_sha256": _sha256(self.manifest_path),
            "source_count": len(self.sources),
            "card_count": len(self.cards),
            "capability_count": len(capabilities),
            "holdout_scenario_count": len(self.scenarios),
            "categories": dict(sorted(categories.items())),
            "source_tiers": dict(sorted(source_tiers.items())),
            "stale_source_ids": stale_sources,
            "claim_boundary": self.rubric["claim_boundary"],
        }

    def search(
        self,
        query: str,
        *,
        limit: int = 8,
        category: str | None = None,
        applies_to: str | None = None,
    ) -> list[KnowledgeHit]:
        if not query.strip():
            raise ValueError("检索问题不能为空")
        if limit < 1 or limit > 50:
            raise ValueError("limit 必须位于 1 到 50")
        literal_terms = _tokenize(query)
        query_terms = _tokenize(_expand_query(query))
        routed_terms = set(query_terms) - set(literal_terms)
        if not query_terms:
            raise ValueError("检索问题没有可用词项")
        hits: list[KnowledgeHit] = []
        for card, fields in zip(self.cards, self._search_documents, strict=True):
            if category and card["category"] != category:
                continue
            if applies_to and applies_to not in card["applies_to"]:
                continue
            score, matched = self._score(query_terms, fields)
            if routed_terms and not routed_terms.intersection(matched):
                score *= 0.15
            if score > 0:
                hits.append(
                    KnowledgeHit(
                        score=score,
                        matched_terms=tuple(matched[:12]),
                        card=card,
                    )
                )
        hits.sort(key=lambda item: (-item.score, item.card["card_id"]))
        return hits[:limit]

    def build_guidance(
        self,
        query: str,
        *,
        limit: int = 8,
        category: str | None = None,
        applies_to: str | None = None,
    ) -> dict[str, Any]:
        hits = self.search(
            query,
            limit=limit,
            category=category,
            applies_to=applies_to,
        )
        source_ids = _ordered_unique(
            source_id for hit in hits for source_id in hit.card["source_ids"]
        )
        return {
            "packet_type": "academic_supervisor_general_guidance",
            "snapshot_id": self.manifest["snapshot_id"],
            "manifest_sha256": _sha256(self.manifest_path),
            "query": query,
            "scope": {
                "category": category,
                "applies_to": applies_to,
                "boundary": (
                    "这是通用科研判断支持，不替代专项领域导师、统计咨询、"
                    "伦理审查、法律意见或目标期刊最新规则。"
                ),
            },
            "guidance": [hit.card["guidance"] for hit in hits],
            "mentor_questions": _ordered_unique(
                question for hit in hits for question in hit.card["mentor_questions"]
            ),
            "checks": _ordered_unique(
                check for hit in hits for check in hit.card["checks"]
            ),
            "red_flags": _ordered_unique(
                red_flag for hit in hits for red_flag in hit.card["red_flags"]
            ),
            "limitations": _ordered_unique(
                limitation for hit in hits for limitation in hit.card["limitations"]
            ),
            "cards": [hit.to_dict(self.sources) for hit in hits],
            "sources": [_public_source(self.sources[source_id]) for source_id in source_ids],
            "agent_instructions": [
                "先判断适用研究范式，再使用卡片；领域专用卡不得冒充通则。",
                "引用来源 ID，区分来源原意、知识卡提炼和当前任务推断。",
                "不得填补用户未提供的研究事实；不确定时转为追问或验证步骤。",
                "遇到伦理、隐私、作者争议或高风险外发时，暂停并升级给有权限的人。",
                "输出应给出最大风险、下一决策和验收条件，不只给格式修改。",
            ],
        }

    def evaluate_retrieval(self, *, limit: int = 8) -> dict[str, Any]:
        case_results: list[dict[str, Any]] = []
        capability_hits = 0
        capability_total = 0
        for scenario in self.scenarios:
            hits = self.search(scenario["prompt"], limit=limit)
            retrieved = {
                capability
                for hit in hits
                for capability in hit.card["capabilities"]
            }
            required = set(scenario["required_capabilities"])
            covered = sorted(required & retrieved)
            missing = sorted(required - retrieved)
            capability_hits += len(covered)
            capability_total += len(required)
            case_results.append(
                {
                    "scenario_id": scenario["scenario_id"],
                    "category": scenario["category"],
                    "severity": scenario["severity"],
                    "passed": not missing,
                    "required_capabilities": sorted(required),
                    "covered_capabilities": covered,
                    "missing_capabilities": missing,
                    "retrieved_card_ids": [hit.card["card_id"] for hit in hits],
                }
            )
        passed = sum(1 for item in case_results if item["passed"])
        return {
            "evaluation_type": "retrieval_capability_coverage",
            "snapshot_id": self.manifest["snapshot_id"],
            "holdout_sha256": _sha256(self.data_root / "evals" / "holdout.jsonl"),
            "top_k": limit,
            "summary": {
                "scenario_count": len(case_results),
                "scenario_passed": passed,
                "scenario_pass_rate": round(passed / len(case_results), 6),
                "required_capability_count": capability_total,
                "covered_capability_count": capability_hits,
                "capability_recall": round(capability_hits / capability_total, 6),
            },
            "cases": case_results,
            "claim_boundary": (
                "该结果只检验冻结问题能否检索到所需能力标签；不检验答案正确性，"
                "更不能证明 Agent 已达到真实导师水平。行为能力须按 mentor_parity_rubric.json 盲评。"
            ),
        }

    def _verify_manifest(self) -> None:
        if self.manifest.get("schema_version") != SCHEMA_VERSION:
            raise ValueError("学术知识快照 schema_version 不受支持")
        files = self.manifest.get("files")
        if not isinstance(files, dict) or not files:
            raise ValueError("学术知识快照 manifest 缺少文件绑定")
        for relative_path, expected_hash in files.items():
            path = (self.data_root / relative_path).resolve()
            if self.data_root not in path.parents:
                raise ValueError(f"manifest 路径越界：{relative_path}")
            if not path.is_file():
                raise FileNotFoundError(f"学术知识文件不存在：{relative_path}")
            actual_hash = _sha256(path)
            if actual_hash != expected_hash:
                raise ValueError(f"学术知识文件哈希不匹配：{relative_path}")
        content_digest = hashlib.sha256(
            "\n".join(f"{name}:{digest}" for name, digest in files.items()).encode("utf-8")
        ).hexdigest()
        if content_digest != self.manifest.get("content_sha256"):
            raise ValueError("学术知识快照内容摘要不匹配")
        if self.manifest.get("snapshot_id") != f"academic-general-v1-{content_digest[:12]}":
            raise ValueError("学术知识快照 ID 与内容不匹配")

    def _validate_records(self) -> None:
        if not self.sources or not self.cards or not self.scenarios:
            raise ValueError("学术知识快照不能包含空的来源、卡片或评测集")
        card_ids = [card.get("card_id") for card in self.cards]
        if None in card_ids or len(card_ids) != len(set(card_ids)):
            raise ValueError("知识卡 card_id 缺失或重复")
        scenario_ids = [scenario.get("scenario_id") for scenario in self.scenarios]
        if None in scenario_ids or len(scenario_ids) != len(set(scenario_ids)):
            raise ValueError("评测 scenario_id 缺失或重复")
        required_card_fields = {
            "card_id",
            "title",
            "category",
            "card_type",
            "applies_to",
            "capabilities",
            "guidance",
            "mentor_questions",
            "checks",
            "red_flags",
            "limitations",
            "source_ids",
            "evidence_level",
            "last_reviewed_at",
        }
        for card in self.cards:
            missing = required_card_fields - card.keys()
            if missing:
                raise ValueError(f"知识卡 {card.get('card_id')} 缺少字段：{sorted(missing)}")
            unknown_sources = set(card["source_ids"]) - self.sources.keys()
            if unknown_sources:
                raise ValueError(
                    f"知识卡 {card['card_id']} 引用了未知来源：{sorted(unknown_sources)}"
                )
            for key in ("applies_to", "capabilities", "mentor_questions", "checks", "red_flags", "limitations", "source_ids"):
                if not isinstance(card[key], list) or not card[key]:
                    raise ValueError(f"知识卡 {card['card_id']} 的 {key} 必须是非空列表")
        known_capabilities = {
            capability for card in self.cards for capability in card["capabilities"]
        }
        for scenario in self.scenarios:
            unknown = set(scenario["required_capabilities"]) - known_capabilities
            if unknown:
                raise ValueError(
                    f"评测 {scenario['scenario_id']} 需要未知能力：{sorted(unknown)}"
                )

    def _card_search_fields(self, card: dict[str, Any]) -> dict[str, Counter[str]]:
        return {
            "identity": Counter(
                _tokenize(
                    " ".join(
                        [
                            card["title"],
                            card["category"],
                            card["card_type"],
                            *card["applies_to"],
                            *card["capabilities"],
                        ]
                    )
                )
            ),
            "guidance": Counter(_tokenize(card["guidance"])),
            "actions": Counter(
                _tokenize(" ".join([*card["mentor_questions"], *card["checks"]]))
            ),
            "risks": Counter(
                _tokenize(" ".join([*card["red_flags"], *card["limitations"]]))
            ),
        }

    def _build_document_frequencies(self) -> Counter[str]:
        frequencies: Counter[str] = Counter()
        for fields in self._search_documents:
            frequencies.update(set().union(*(field.keys() for field in fields.values())))
        return frequencies

    def _score(
        self, query_terms: list[str], fields: dict[str, Counter[str]]
    ) -> tuple[float, list[str]]:
        weights = {"identity": 4.0, "guidance": 2.0, "actions": 1.4, "risks": 1.6}
        query_counts = Counter(query_terms)
        matched: list[tuple[float, str]] = []
        score = 0.0
        document_count = len(self.cards)
        for term, query_count in query_counts.items():
            term_score = 0.0
            idf = math.log((document_count + 1) / (self._document_frequencies[term] + 1)) + 1
            for field_name, field_terms in fields.items():
                frequency = field_terms[term]
                if frequency:
                    term_score += weights[field_name] * (1 + math.log(frequency))
            if term_score:
                weighted = term_score * idf * (1 + math.log(query_count))
                score += weighted
                matched.append((weighted, term))
        matched.sort(key=lambda item: (-item[0], item[1]))
        return score, [term for _, term in matched]


def build_manifest(data_root: str | Path = DEFAULT_DATA_ROOT) -> dict[str, Any]:
    root = Path(data_root).resolve()
    files = [
        root / "sources.jsonl",
        *sorted((root / "cards").glob("*.jsonl")),
        root / "evals" / "holdout.jsonl",
        root / "evals" / "mentor_parity_rubric.json",
    ]
    if any(not path.is_file() for path in files):
        missing = [str(path) for path in files if not path.is_file()]
        raise FileNotFoundError(f"无法构建知识快照，缺少文件：{missing}")
    bindings = {
        path.relative_to(root).as_posix(): _sha256(path)
        for path in files
    }
    content_digest = hashlib.sha256(
        "\n".join(f"{name}:{digest}" for name, digest in bindings.items()).encode("utf-8")
    ).hexdigest()
    return {
        "schema_version": SCHEMA_VERSION,
        "snapshot_id": f"academic-general-v1-{content_digest[:12]}",
        "created_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "content_sha256": content_digest,
        "files": bindings,
        "claim_boundary": (
            "基础通用科研能力快照；不包含特定学科前沿知识，不能单独证明 Agent 达到导师水平。"
        ),
    }


def write_manifest(data_root: str | Path = DEFAULT_DATA_ROOT) -> Path:
    root = Path(data_root).resolve()
    path = root / "manifest.json"
    payload = build_manifest(root)
    path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return path


def _expand_query(query: str) -> str:
    expansions = {
        "p值": "p_value_limits effect_size_uncertainty statistical_reasoning",
        "显著": "p_value_limits effect_size_uncertainty absence_of_evidence",
        "没有差异": "absence_of_evidence power_and_precision equivalence_reasoning",
        "因果": "association_not_causation alternative_explanations design_claim_alignment",
        "导致": "association_not_causation alternative_explanations design_claim_alignment",
        "提升了": "association_not_causation alternative_explanations design_claim_alignment",
        "首创": "novelty_calibration search_coverage contradictory_evidence",
        "系统综述": "review_protocol selection_transparency bias_and_heterogeneity",
        "数据已经看过": "exploratory_confirmatory_split harking_risk transparent_deviation",
        "一开始就设定": "exploratory_confirmatory_split harking_risk transparent_deviation",
        "访谈": "qualitative_reflexivity qualitative_sampling_rationale method_fit",
        "测试集": "test_leakage baseline_fairness uncertainty_robustness",
        "公开": "open_as_possible_closed_as_necessary privacy_ethics data_governance",
        "复现": "artifact_claim_alignment environment_provenance reproduction_boundary",
        "参考文献": "citation_verification no_fabrication provenance",
        "署名": "authorship_criteria contribution_transparency power_conflict_escalation",
        "作者": "authorship_criteria contribution_transparency",
        "智能体": "problem_decomposition feasibility_and_falsifiability next_decision",
        "证明我是对的": "disconfirmation alternative_explanations decision_log",
    }
    additions = [value for key, value in expansions.items() if key in query]
    return " ".join([query, *additions])


def _tokenize(text: str) -> list[str]:
    normalized = text.lower().replace("p-value", "p值").replace("p value", "p值")
    tokens = re.findall(r"[a-z][a-z0-9_]{1,}|[\u3400-\u9fff]+|\d+(?:\.\d+)?", normalized)
    result: list[str] = []
    for token in tokens:
        if re.fullmatch(r"[\u3400-\u9fff]+", token):
            if len(token) == 1:
                result.append(token)
            else:
                result.extend(token[index : index + 2] for index in range(len(token) - 1))
                result.extend(token[index : index + 3] for index in range(len(token) - 2))
        else:
            result.append(token)
    return result


def _public_source(source: dict[str, Any]) -> dict[str, Any]:
    return {
        key: source[key]
        for key in (
            "source_id",
            "title",
            "organization",
            "url",
            "source_type",
            "authority_tier",
            "domains",
            "last_checked_at",
            "intended_use",
            "notes",
        )
    }


def _source_is_stale(source: dict[str, Any]) -> bool:
    checked = date.fromisoformat(source["last_checked_at"][:10])
    return (date.today() - checked).days > int(source["refresh_interval_days"])


def _read_json(path: Path) -> dict[str, Any]:
    if not path.is_file():
        raise FileNotFoundError(f"文件不存在：{path}")
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise ValueError(f"JSON 顶层必须是对象：{path}")
    return payload


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.is_file():
        raise FileNotFoundError(f"文件不存在：{path}")
    records: list[dict[str, Any]] = []
    for line_number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        try:
            record = json.loads(line)
        except json.JSONDecodeError as exc:
            raise ValueError(f"无效 JSONL：{path}:{line_number}: {exc}") from exc
        if not isinstance(record, dict):
            raise ValueError(f"JSONL 记录必须是对象：{path}:{line_number}")
        records.append(record)
    return records


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _ordered_unique(values: Iterable[str]) -> list[str]:
    return list(dict.fromkeys(values))
