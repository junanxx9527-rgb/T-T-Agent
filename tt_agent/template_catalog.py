from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from .rules import load_rule_pack


BUILTIN_TEMPLATE_ROOT = Path(__file__).resolve().parent / "template_data"


@dataclass(frozen=True, slots=True)
class TemplateSource:
    title: str
    url: str
    kind: str
    accessed_on: str
    official: bool = True


@dataclass(frozen=True, slots=True)
class TemplateEntry:
    id: str
    name: str
    publisher: str
    publication: str
    version: str
    coverage: str
    reviewed_on: str
    rule_pack: str
    aliases: tuple[str, ...] = ()
    supported_scope: tuple[str, ...] = ()
    unsupported_scope: tuple[str, ...] = ()
    warning: str = ""
    sources: tuple[TemplateSource, ...] = ()
    catalog_root: Path = field(default=BUILTIN_TEMPLATE_ROOT, repr=False, compare=False)

    def to_dict(self, *, include_rule_path: bool = True) -> dict[str, Any]:
        payload = asdict(self)
        payload.pop("catalog_root", None)
        if include_rule_path:
            payload["resolved_rule_pack"] = str(self.resolved_rule_pack)
        return payload

    @property
    def resolved_rule_pack(self) -> Path:
        root = self.catalog_root.resolve()
        candidate = (root / self.rule_pack).resolve()
        try:
            candidate.relative_to(root)
        except ValueError as exc:
            raise ValueError(f"模板规则路径越出目录：{self.rule_pack}") from exc
        return candidate


class TemplateCatalog:
    def __init__(self, root: str | Path | None = None) -> None:
        self.root = Path(root or BUILTIN_TEMPLATE_ROOT).resolve()
        self.entries = self._load()
        self._by_id = {entry.id: entry for entry in self.entries}

    def list(self) -> list[TemplateEntry]:
        return list(self.entries)

    def get(self, template_id: str) -> TemplateEntry:
        key = template_id.strip().casefold()
        if key in self._by_id:
            return self._by_id[key]
        exact_aliases = [
            entry
            for entry in self.entries
            if key in {_normalize(alias) for alias in entry.aliases}
        ]
        if len(exact_aliases) == 1:
            return exact_aliases[0]
        raise KeyError(f"模板不存在：{template_id}")

    def search(self, query: str) -> list[TemplateEntry]:
        normalized = _normalize(query)
        if not normalized:
            return self.list()
        query_tokens = set(normalized.split())
        scored: list[tuple[int, str, TemplateEntry]] = []
        for entry in self.entries:
            aliases = {_normalize(alias) for alias in entry.aliases}
            primary = {
                _normalize(entry.id),
                _normalize(entry.name),
                _normalize(entry.publication),
                _normalize(entry.publisher),
            }
            fields = primary | aliases
            score = 0
            if normalized == _normalize(entry.id):
                score = 100
            elif normalized in aliases:
                score = 90
            elif any(normalized in field for field in fields):
                score = 60
            else:
                field_tokens = set(" ".join(fields).split())
                if query_tokens and query_tokens <= field_tokens:
                    score = 40
            if score:
                scored.append((score, entry.name.casefold(), entry))
        return [item[2] for item in sorted(scored, key=lambda item: (-item[0], item[1]))]

    def rule_pack_path(self, template_id: str) -> Path:
        entry = self.get(template_id)
        path = entry.resolved_rule_pack
        if not path.is_file():
            raise FileNotFoundError(f"模板规则包不存在：{path}")
        load_rule_pack(path)
        return path

    def _load(self) -> list[TemplateEntry]:
        catalog_path = self.root / "catalog.json"
        with catalog_path.open("r", encoding="utf-8") as stream:
            payload = json.load(stream)
        if payload.get("schema_version") != "1.0":
            raise ValueError("不支持的模板目录版本")
        entries: list[TemplateEntry] = []
        seen: set[str] = set()
        for item in payload.get("templates", []):
            template_id = str(item["id"]).strip().casefold()
            if not template_id or template_id in seen:
                raise ValueError(f"模板 ID 为空或重复：{template_id}")
            seen.add(template_id)
            coverage = item.get("coverage")
            if coverage not in {"full", "partial"}:
                raise ValueError(f"模板 {template_id} coverage 必须是 full 或 partial")
            sources = tuple(TemplateSource(**source) for source in item.get("sources", []))
            if not sources or any(
                not source.official or not source.url.startswith("https://")
                for source in sources
            ):
                raise ValueError(f"模板 {template_id} 缺少 HTTPS 官方来源")
            entry = TemplateEntry(
                id=template_id,
                name=item["name"],
                publisher=item["publisher"],
                publication=item["publication"],
                version=str(item["version"]),
                coverage=coverage,
                reviewed_on=item["reviewed_on"],
                rule_pack=item["rule_pack"],
                aliases=tuple(item.get("aliases", [])),
                supported_scope=tuple(item.get("supported_scope", [])),
                unsupported_scope=tuple(item.get("unsupported_scope", [])),
                warning=item.get("warning", ""),
                sources=sources,
                catalog_root=self.root,
            )
            self._validate_entry(entry)
            entries.append(entry)
        return sorted(entries, key=lambda entry: entry.name.casefold())

    @staticmethod
    def _validate_entry(entry: TemplateEntry) -> None:
        if not entry.name.strip() or not entry.publication.strip():
            raise ValueError(f"模板 {entry.id} 缺少名称或刊物")
        if entry.coverage == "partial" and not entry.unsupported_scope:
            raise ValueError(f"部分覆盖模板 {entry.id} 必须声明未支持范围")
        path = entry.resolved_rule_pack
        if not path.is_file():
            raise FileNotFoundError(f"模板规则包不存在：{path}")
        rules = load_rule_pack(path)
        if rules.source.get("catalog_template_id") != entry.id:
            raise ValueError(f"模板 {entry.id} 与规则包来源标识不一致")


def _normalize(value: str) -> str:
    return " ".join(re.findall(r"[a-z0-9]+", value.casefold()))
