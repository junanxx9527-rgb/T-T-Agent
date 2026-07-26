from __future__ import annotations

import json
import os
import re
import subprocess
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any


@dataclass(frozen=True, slots=True)
class ActiveDocument:
    editor: str
    editor_label: str
    progid: str
    path: str
    name: str
    read_only: bool
    saved: bool

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


EDITOR_DEFINITIONS = {
    "word": {
        "label": "Microsoft Word",
        "progids": ("Word.Application",),
    },
    "wps": {
        "label": "WPS Writer",
        "progids": ("Kwps.Application", "Wps.Application"),
    },
}


_ACTIVE_DOCUMENT_SCRIPT = r"""
$ErrorActionPreference = 'Stop'
$utf8 = New-Object System.Text.UTF8Encoding($false)
[Console]::OutputEncoding = $utf8
$OutputEncoding = $utf8
$progids = $env:TT_AGENT_EDITOR_PROGIDS -split ';'
$application = $null
$document = $null
$activeProgid = $null
try {
    foreach ($progid in $progids) {
        try {
            $application = [Runtime.InteropServices.Marshal]::GetActiveObject($progid)
            if ($null -ne $application) {
                $activeProgid = $progid
                break
            }
        }
        catch {
            $application = $null
        }
    }
    if ($null -eq $application) {
        throw '没有检测到正在运行的编辑器实例'
    }
    $document = $application.ActiveDocument
    if ($null -eq $document) {
        throw '编辑器中没有活动文档'
    }
    $saved = $false
    $readOnly = $false
    try { $saved = [bool]$document.Saved } catch { $saved = $false }
    try { $readOnly = [bool]$document.ReadOnly } catch { $readOnly = $false }
    [pscustomobject]@{
        progid = $activeProgid
        path = [string]$document.FullName
        name = [string]$document.Name
        saved = $saved
        read_only = $readOnly
    } | ConvertTo-Json -Compress
}
finally {
    if ($null -ne $document) {
        [void][Runtime.InteropServices.Marshal]::ReleaseComObject($document)
    }
    if ($null -ne $application) {
        [void][Runtime.InteropServices.Marshal]::ReleaseComObject($application)
    }
}
"""


def get_active_document(editor: str) -> ActiveDocument:
    if os.name != "nt":
        raise RuntimeError("活动文档桥接目前仅支持 Windows。")
    definition = EDITOR_DEFINITIONS.get(editor)
    if definition is None:
        choices = "、".join(EDITOR_DEFINITIONS)
        raise ValueError(f"不支持的编辑器：{editor}；应为：{choices}")

    environment = os.environ.copy()
    environment["TT_AGENT_EDITOR_PROGIDS"] = ";".join(definition["progids"])
    result = subprocess.run(
        [
            "powershell",
            "-NoProfile",
            "-NonInteractive",
            "-Command",
            _ACTIVE_DOCUMENT_SCRIPT,
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=15,
        check=False,
        env=environment,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    if result.returncode != 0:
        detail = _last_error_line(result.stderr or result.stdout)
        raise RuntimeError(
            f"无法读取 {definition['label']} 活动文档。"
            f"请确认编辑器已经打开文档；原始信息：{detail}"
        )
    try:
        payload = json.loads(result.stdout.strip())
    except json.JSONDecodeError as exc:
        raise RuntimeError(
            f"{definition['label']} 返回了无法识别的活动文档信息。"
        ) from exc

    document = ActiveDocument(
        editor=editor,
        editor_label=definition["label"],
        progid=str(payload.get("progid") or ""),
        path=str(payload.get("path") or ""),
        name=str(payload.get("name") or ""),
        read_only=bool(payload.get("read_only", False)),
        saved=bool(payload.get("saved", False)),
    )
    return _validate_active_document(document)


def open_document_in_editor(document_path: str | Path, editor: str) -> Path:
    if os.name != "nt":
        raise RuntimeError("指定编辑器打开文档目前仅支持 Windows。")
    definition = EDITOR_DEFINITIONS.get(editor)
    if definition is None:
        choices = "、".join(EDITOR_DEFINITIONS)
        raise ValueError(f"不支持的编辑器：{editor}；应为：{choices}")
    document = Path(document_path).expanduser().resolve()
    if not document.is_file():
        raise FileNotFoundError(f"要打开的文档不存在：{document}")
    if document.suffix.lower() != ".docx":
        raise ValueError("指定编辑器打开功能目前只接受 .docx。")

    executable = _find_editor_executable(definition["progids"])
    if executable is None:
        raise RuntimeError(
            f"未找到 {definition['label']} 的本地可执行文件。"
            "请先运行环境检查或重新安装编辑器。"
        )
    subprocess.Popen(
        [str(executable), str(document)],
        close_fds=True,
        creationflags=getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0),
    )
    return document


def _validate_active_document(document: ActiveDocument) -> ActiveDocument:
    if not document.saved:
        raise RuntimeError(
            f"{document.editor_label} 中的活动文档有未保存修改。"
            "请先保存，Agent 才会读取磁盘上的确定版本。"
        )
    path = Path(document.path).expanduser()
    if not path.is_absolute() or not path.is_file():
        raise RuntimeError(
            f"{document.editor_label} 的活动文档还没有有效的本地文件路径。"
            "请先将文档保存到本地。"
        )
    if path.suffix.lower() != ".docx":
        raise RuntimeError(
            f"当前活动文档是 {path.suffix or '未知格式'}；"
            "格式化 MVP 需要先另存为 .docx。"
        )
    return ActiveDocument(
        editor=document.editor,
        editor_label=document.editor_label,
        progid=document.progid,
        path=str(path.resolve()),
        name=document.name or path.name,
        read_only=document.read_only,
        saved=document.saved,
    )


def _last_error_line(value: str) -> str:
    lines = [line.strip() for line in value.splitlines() if line.strip()]
    return lines[0] if lines else "未知错误"


def _find_editor_executable(progids: tuple[str, ...]) -> Path | None:
    try:
        import winreg
    except ImportError:
        return None
    views = tuple(
        dict.fromkeys(
            (
                0,
                getattr(winreg, "KEY_WOW64_64KEY", 0),
                getattr(winreg, "KEY_WOW64_32KEY", 0),
            )
        )
    )
    for progid in progids:
        for view in views:
            clsid = _registry_default(fr"{progid}\CLSID", view)
            if not clsid:
                continue
            server = _registry_default(fr"CLSID\{clsid}\LocalServer32", view)
            executable = _server_executable(server)
            if executable and executable.is_file():
                return executable.resolve()
    return None


def _registry_default(subkey: str, view: int) -> str | None:
    try:
        import winreg

        access = winreg.KEY_READ | view
        with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, subkey, 0, access) as key:
            value, _ = winreg.QueryValueEx(key, None)
            return str(value) if value else None
    except (ImportError, FileNotFoundError, OSError):
        return None


def _server_executable(command: str | None) -> Path | None:
    if not command:
        return None
    value = command.strip()
    if value.startswith('"'):
        end = value.find('"', 1)
        return Path(value[1:end]) if end > 1 else None
    match = re.match(r"(?i)^(.+?\.exe)(?:\s|$)", value)
    return Path(match.group(1)) if match else None
