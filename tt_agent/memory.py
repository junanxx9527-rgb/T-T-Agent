from __future__ import annotations

import hashlib
import json
import re
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from .agent_models import utc_now
from .models import FormatRulePack
from .rules import load_rule_pack, save_rule_pack


@dataclass(frozen=True, slots=True)
class LocalRuleEntry:
    key: str
    id: str
    name: str
    version: str
    path: str
    sha256: str
    confirmed_at: str
    scope: str = "local_private"
    source_type: str = "unknown"

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class LocalRuleMemory:
    """Store confirmed rule packs locally without document content."""

    def __init__(self, root: str | Path) -> None:
        self.root = Path(root).resolve()

    def remember(self, rules: FormatRulePack) -> Path:
        pack_dir = self.root / _safe_name(rules.id)
        destination = pack_dir / f"{_safe_name(rules.version)}.json"
        digest = _rule_pack_digest(rules.to_dict())
        if destination.exists():
            existing_payload = json.loads(destination.read_text(encoding="utf-8"))
            if _rule_pack_digest(existing_payload) != digest:
                destination = pack_dir / f"{_safe_name(rules.version)}-{digest[:8]}.json"
        save_rule_pack(rules, destination)
        self._update_index(rules, destination, digest)
        return destination

    def list(self) -> list[LocalRuleEntry]:
        return sorted(
            self._load_entries(),
            key=lambda item: (item.name.casefold(), item.version, item.confirmed_at),
        )

    def search(self, query: str) -> list[LocalRuleEntry]:
        normalized = _normalize(query)
        if not normalized:
            return self.list()
        return [
            entry
            for entry in self.list()
            if any(
                normalized in _normalize(value)
                for value in (
                    entry.key,
                    entry.id,
                    entry.name,
                    entry.version,
                    entry.source_type,
                )
            )
        ]

    def get(self, selector: str) -> LocalRuleEntry:
        key = selector.strip().casefold()
        entries = self._load_entries()
        exact = [entry for entry in entries if entry.key.casefold() == key]
        if len(exact) == 1:
            return exact[0]
        versioned = [
            entry
            for entry in entries
            if f"{entry.id}@{entry.version}".casefold() == key
        ]
        candidates = versioned or [entry for entry in entries if entry.id.casefold() == key]
        if not candidates:
            raise KeyError(f"本地规则不存在：{selector}")
        return max(candidates, key=lambda item: (item.confirmed_at, item.key))

    def rule_pack_path(self, selector: str) -> Path:
        entry = self.get(selector)
        path = self._resolve_entry_path(entry)
        if not path.is_file():
            raise FileNotFoundError(f"本地规则文件不存在：{path}")
        payload = json.loads(path.read_text(encoding="utf-8"))
        digest = _rule_pack_digest(payload)
        if digest != entry.sha256:
            raise ValueError(
                f"本地规则完整性校验失败：{entry.key}，索引与文件 SHA-256 不一致"
            )
        load_rule_pack(path)
        return path

    def _load_entries(self) -> list[LocalRuleEntry]:
        index_path = self.root / "index.json"
        if not index_path.exists():
            return []
        payload = json.loads(index_path.read_text(encoding="utf-8"))
        if payload.get("schema_version") != "1.0":
            raise ValueError("不支持的本地规则目录版本")
        entries = []
        for item in payload.get("rule_packs", []):
            data = dict(item)
            data.setdefault(
                "key",
                f"{data['id']}@{data['version']}#{data['sha256'][:8]}",
            )
            data.setdefault("scope", "local_private")
            data.setdefault("source_type", "unknown")
            entries.append(LocalRuleEntry(**data))
        keys = [entry.key.casefold() for entry in entries]
        if len(keys) != len(set(keys)):
            raise ValueError("本地规则目录包含重复键")
        return entries

    def _resolve_entry_path(self, entry: LocalRuleEntry) -> Path:
        candidate = Path(entry.path)
        if not candidate.is_absolute():
            candidate = self.root / candidate
        resolved = candidate.resolve()
        try:
            resolved.relative_to(self.root)
        except ValueError as exc:
            raise ValueError(f"本地规则路径越出目录：{entry.path}") from exc
        return resolved

    def _update_index(self, rules: FormatRulePack, destination: Path, digest: str) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        index_path = self.root / "index.json"
        index = {"schema_version": "1.0", "rule_packs": []}
        if index_path.exists():
            index = json.loads(index_path.read_text(encoding="utf-8"))
        key = f"{rules.id}@{rules.version}#{digest[:8]}"
        entries = [
            item
            for item in index.get("rule_packs", [])
            if item.get("key") != key
            and not (
                item.get("id") == rules.id
                and item.get("version") == rules.version
                and item.get("sha256") == digest
            )
        ]
        relative_path = destination.resolve().relative_to(self.root).as_posix()
        entries.append(
            {
                "key": key,
                "id": rules.id,
                "name": rules.name,
                "version": rules.version,
                "path": relative_path,
                "sha256": digest,
                "confirmed_at": utc_now(),
                "scope": "local_private",
                "source_type": str(rules.source.get("type") or "unknown"),
            }
        )
        index["rule_packs"] = sorted(
            entries,
            key=lambda item: (item["id"], item["version"], item["sha256"]),
        )
        index_path.write_text(
            json.dumps(index, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )


def _safe_name(value: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "-", value).strip(".-")
    return cleaned or "rule-pack"


def _normalize(value: str) -> str:
    return " ".join(value.casefold().split())


def _rule_pack_digest(payload: dict[str, Any]) -> str:
    canonical = json.dumps(
        payload,
        ensure_ascii=False,
        sort_keys=True,
    ).encode("utf-8")
    return hashlib.sha256(canonical).hexdigest()
