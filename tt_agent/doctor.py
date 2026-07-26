from __future__ import annotations

import importlib
import importlib.metadata
import json
import os
import platform
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def collect_doctor_report(workspace: str | Path | None = None) -> dict[str, Any]:
    workspace_path = Path(workspace or Path.cwd()).resolve()
    checks = [
        _python_check(),
        _package_check("python-docx", "docx", required=True),
        _package_check("pypdf", "pypdf", required=True),
        _package_check("pywebview", "webview", required=os.name == "nt"),
        _web_assets_check(),
        _tk_check(),
        _workspace_check(workspace_path),
        _editor_check("word"),
        _editor_check("wps"),
    ]
    required_failures = [
        check for check in checks if check["required"] and check["status"] == "fail"
    ]
    return {
        "schema_version": "1.0",
        "created_at": datetime.now(timezone.utc).isoformat(),
        "passed": not required_failures,
        "system": {
            "platform": platform.platform(),
            "machine": platform.machine(),
            "python": sys.version.split()[0],
            "executable": sys.executable,
            "frozen": bool(getattr(sys, "frozen", False)),
            "workspace": str(workspace_path),
        },
        "summary": {
            "pass": sum(check["status"] == "pass" for check in checks),
            "warning": sum(check["status"] == "warning" for check in checks),
            "fail": sum(check["status"] == "fail" for check in checks),
            "required_failures": len(required_failures),
        },
        "checks": checks,
    }


def write_doctor_report(report: dict[str, Any], path: str | Path) -> Path:
    output = Path(path).resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return output


def format_doctor_report(report: dict[str, Any]) -> str:
    labels = {
        "pass": "\u901a\u8fc7",
        "warning": "\u63d0\u793a",
        "fail": "\u5931\u8d25",
    }
    available = "\u53ef\u8fd0\u884c" if report["passed"] else "\u4e0d\u53ef\u8fd0\u884c"
    lines = [
        "T-T Agent \u73af\u5883\u68c0\u67e5",
        f"\u603b\u4f53\u72b6\u6001\uff1a{available}",
        "",
    ]
    for check in report["checks"]:
        lines.append(
            f"[{labels[check['status']]}] {check['label']}\uff1a{check['detail']}"
        )
    return "\n".join(lines)


def _python_check() -> dict[str, Any]:
    supported = sys.version_info >= (3, 11)
    return _check(
        "python",
        "Python \u8fd0\u884c\u65f6",
        "pass" if supported else "fail",
        required=True,
        detail=f"{platform.python_implementation()} {platform.python_version()}",
    )


def _package_check(name: str, module: str, *, required: bool) -> dict[str, Any]:
    try:
        importlib.import_module(module)
        version = importlib.metadata.version(name)
        return _check(
            f"package:{name}",
            name,
            "pass",
            required=required,
            detail=f"\u5df2\u5b89\u88c5 {version}",
        )
    except (ImportError, importlib.metadata.PackageNotFoundError) as exc:
        return _check(
            f"package:{name}",
            name,
            "fail" if required else "warning",
            required=required,
            detail=f"\u4e0d\u53ef\u7528\uff1a{exc}",
        )


def _tk_check() -> dict[str, Any]:
    try:
        import tkinter

        detail = f"Tcl/Tk {tkinter.TclVersion}/{tkinter.TkVersion}"
        return _check(
            "tkinter",
            "\u684c\u9762\u754c\u9762",
            "pass",
            required=True,
            detail=detail,
        )
    except ImportError as exc:
        return _check(
            "tkinter",
            "\u684c\u9762\u754c\u9762",
            "fail",
            required=True,
            detail=f"Tk \u4e0d\u53ef\u7528\uff1a{exc}",
        )


def _web_assets_check() -> dict[str, Any]:
    root = Path(__file__).resolve().parent / "web_dist"
    index = root / "index.html"
    assets = root / "assets"
    scripts = list(assets.glob("*.js")) if assets.is_dir() else []
    styles = list(assets.glob("*.css")) if assets.is_dir() else []
    if index.is_file() and scripts and styles:
        return _check(
            "web-workspace",
            "React 工作区资源",
            "pass",
            required=True,
            detail=f"index.html；JS {len(scripts)}；CSS {len(styles)}",
        )
    return _check(
        "web-workspace",
        "React 工作区资源",
        "fail",
        required=True,
        detail=f"前端构建不完整：{root}",
    )
def _workspace_check(workspace: Path) -> dict[str, Any]:
    try:
        workspace.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(
            prefix=".tt-agent-doctor-", dir=workspace, delete=False
        ) as handle:
            marker = Path(handle.name)
            handle.write(b"ok")
        marker.unlink()
        return _check(
            "workspace",
            "\u9879\u76ee\u76ee\u5f55\u5199\u5165",
            "pass",
            required=True,
            detail=str(workspace),
        )
    except OSError as exc:
        return _check(
            "workspace",
            "\u9879\u76ee\u76ee\u5f55\u5199\u5165",
            "fail",
            required=True,
            detail=f"\u4e0d\u53ef\u5199\uff1a{exc}",
        )


def _editor_check(editor: str) -> dict[str, Any]:
    if os.name != "nt":
        return _check(
            f"editor:{editor}",
            _editor_label(editor),
            "warning",
            required=False,
            detail="\u4ec5\u5728 Windows \u4e0a\u68c0\u6d4b",
        )
    evidence = _detect_windows_editor(editor)
    if evidence:
        return _check(
            f"editor:{editor}",
            _editor_label(editor),
            "pass",
            required=False,
            detail=evidence,
        )
    capability = "\u672c\u5730 PDF \u5bfc\u51fa\u4e0d\u53ef\u7528"
    return _check(
        f"editor:{editor}",
        _editor_label(editor),
        "warning",
        required=False,
        detail=f"\u672a\u68c0\u6d4b\u5230\uff1b{capability}",
    )


def _detect_windows_editor(editor: str) -> str | None:
    definitions = {
        "word": {
            "progids": ["Word.Application"],
            "paths": [
                Path(os.environ.get("ProgramFiles", r"C:\Program Files"))
                / "Microsoft Office/root/Office16/WINWORD.EXE",
                Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"))
                / "Microsoft Office/root/Office16/WINWORD.EXE",
            ],
        },
        "wps": {
            "progids": ["Kwps.Application", "Wps.Application"],
            "paths": [
                Path(os.environ.get("ProgramFiles", r"C:\Program Files"))
                / "Kingsoft/WPS Office",
                Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"))
                / "Kingsoft/WPS Office",
                Path(os.environ.get("LOCALAPPDATA", "")) / "Kingsoft/WPS Office",
            ],
        },
    }
    definition = definitions[editor]
    for progid in definition["progids"]:
        clsid = _registry_default(fr"{progid}\CLSID")
        if clsid:
            server = _registry_default(fr"CLSID\{clsid}\LocalServer32")
            registered = f"\u5df2\u6ce8\u518c {progid}"
            return registered + (f"\uff1b{server}" if server else "")
    for path in definition["paths"]:
        try:
            if path.exists():
                return f"\u68c0\u6d4b\u5230 {path}"
        except OSError:
            continue
    return None


def _registry_default(subkey: str) -> str | None:
    try:
        import winreg
        views = tuple(
            dict.fromkeys(
                (
                    0,
                    getattr(winreg, "KEY_WOW64_64KEY", 0),
                    getattr(winreg, "KEY_WOW64_32KEY", 0),
                )
            )
        )
        for view in views:
            try:
                with winreg.OpenKey(
                    winreg.HKEY_CLASSES_ROOT,
                    subkey,
                    0,
                    winreg.KEY_READ | view,
                ) as key:
                    value, _ = winreg.QueryValueEx(key, None)
                    if value:
                        return str(value)
            except (FileNotFoundError, OSError):
                continue
        return None
    except (ImportError, FileNotFoundError, OSError):
        return None


def _editor_label(editor: str) -> str:
    return "Microsoft Word / PDF" if editor == "word" else "WPS Writer / PDF"


def _check(
    check_id: str,
    label: str,
    status: str,
    *,
    required: bool,
    detail: str,
) -> dict[str, Any]:
    return {
        "id": check_id,
        "label": label,
        "status": status,
        "required": required,
        "detail": detail,
    }
