from __future__ import annotations

import json
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from .agent_models import utc_now


CONVERSATION_FILE = "agent-conversation.json"
ALLOWED_ATTACHMENT_SUFFIXES = {
    ".docx", ".pdf", ".epub", ".txt", ".md", ".json", ".ris"
}
MAX_MESSAGE_CHARACTERS = 20_000
MAX_ATTACHMENTS = 8


@dataclass(slots=True)
class ConversationMessage:
    id: str
    role: str
    content: str
    attachments: list[str] = field(default_factory=list)
    action: dict[str, Any] | None = None
    created_at: str = field(default_factory=utc_now)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "ConversationMessage":
        return cls(**data)


class ConversationManager:
    """Local conversation history; it never performs network or document edits."""

    def __init__(self, data_root: str | Path) -> None:
        self.data_root = Path(data_root).expanduser().resolve()

    def list_messages(self, project_dir: str | Path | None = None) -> list[ConversationMessage]:
        payload = self._load(project_dir)
        return [ConversationMessage.from_dict(item) for item in payload["messages"]]

    def append(
        self,
        role: str,
        content: str,
        *,
        project_dir: str | Path | None = None,
        attachments: list[str] | None = None,
        action: dict[str, Any] | None = None,
    ) -> ConversationMessage:
        if role not in {"user", "assistant"}:
            raise ValueError("Conversation role must be user or assistant")
        cleaned = content.strip()
        if not cleaned:
            raise ValueError("Conversation message cannot be empty")
        if len(cleaned) > MAX_MESSAGE_CHARACTERS:
            raise ValueError(
                f"Conversation message cannot exceed {MAX_MESSAGE_CHARACTERS} characters"
            )
        normalized_attachments = self._validate_attachments(attachments or [])
        message = ConversationMessage(
            id=str(uuid.uuid4()),
            role=role,
            content=cleaned,
            attachments=normalized_attachments,
            action=action,
        )
        payload = self._load(project_dir)
        payload["messages"].append(message.to_dict())
        payload["updated_at"] = utc_now()
        self._save(project_dir, payload)
        return message

    def payload(self, project_dir: str | Path | None = None) -> dict[str, Any]:
        path = self._path(project_dir)
        payload = self._load(project_dir)
        return {
            "schema_version": "1.0",
            "scope": "workspace" if project_dir is not None else "home",
            "project_dir": (
                str(Path(project_dir).expanduser().resolve())
                if project_dir is not None
                else None
            ),
            "messages": payload["messages"],
            "storage_file": str(path),
            "network_used": bool(payload.get("network_used", False)),
        }

    def mark_network_used(self, project_dir: str | Path | None = None) -> None:
        payload = self._load(project_dir)
        payload["network_used"] = True
        payload["updated_at"] = utc_now()
        self._save(project_dir, payload)

    def _path(self, project_dir: str | Path | None) -> Path:
        if project_dir is None:
            return self.data_root / "conversations" / "home.json"
        return Path(project_dir).expanduser().resolve() / CONVERSATION_FILE

    def _load(self, project_dir: str | Path | None) -> dict[str, Any]:
        path = self._path(project_dir)
        if not path.is_file():
            return {
                "schema_version": "1.0",
                "scope": "workspace" if project_dir is not None else "home",
                "messages": [],
                "network_used": False,
                "updated_at": utc_now(),
            }
        payload = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(payload, dict) or payload.get("schema_version") != "1.0":
            raise RuntimeError(f"Unsupported conversation format: {path}")
        expected_scope = "workspace" if project_dir is not None else "home"
        if payload.get("scope") != expected_scope:
            raise RuntimeError(f"Conversation scope mismatch: {path}")
        messages = payload.get("messages")
        if not isinstance(messages, list):
            raise RuntimeError(f"Conversation messages must be a list: {path}")
        for item in messages:
            if not isinstance(item, dict):
                raise RuntimeError(f"Conversation message is invalid: {path}")
            message = ConversationMessage.from_dict(item)
            if message.role not in {"user", "assistant"}:
                raise RuntimeError(f"Conversation role is invalid: {path}")
        if not isinstance(payload.get("network_used", False), bool):
            raise RuntimeError(f"Conversation network flag is invalid: {path}")
        return payload

    def _save(self, project_dir: str | Path | None, payload: dict[str, Any]) -> None:
        path = self._path(project_dir)
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_suffix(path.suffix + ".tmp")
        temporary.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        temporary.replace(path)

    @staticmethod
    def _validate_attachments(values: list[str]) -> list[str]:
        if len(values) > MAX_ATTACHMENTS:
            raise ValueError(f"A message can attach at most {MAX_ATTACHMENTS} files")
        normalized: list[str] = []
        for value in values:
            path = Path(value).expanduser().resolve()
            if not path.is_file():
                raise FileNotFoundError(path)
            if path.suffix.casefold() not in ALLOWED_ATTACHMENT_SUFFIXES:
                raise ValueError(f"Unsupported conversation attachment: {path.suffix}")
            text = str(path)
            if text not in normalized:
                normalized.append(text)
        return normalized
