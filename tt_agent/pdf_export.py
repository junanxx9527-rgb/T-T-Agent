from __future__ import annotations

import hashlib
import os
import subprocess
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from pypdf import PdfReader


PDF_PROVIDERS = {
    "word": {
        "label": "Microsoft Word",
        "progids": ("Word.Application",),
    },
    "wps": {
        "label": "WPS Writer",
        "progids": ("Kwps.Application", "Wps.Application"),
    },
}


@dataclass(frozen=True, slots=True)
class PdfExportAttempt:
    provider: str
    progid: str
    succeeded: bool
    error: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True, slots=True)
class PdfExportResult:
    path: Path
    provider: str
    provider_label: str
    progid: str
    page_count: int
    size_bytes: int
    source_sha256: str
    output_sha256: str
    attempts: tuple[PdfExportAttempt, ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "path": str(self.path),
            "provider": self.provider,
            "provider_label": self.provider_label,
            "progid": self.progid,
            "page_count": self.page_count,
            "size_bytes": self.size_bytes,
            "source_sha256": self.source_sha256,
            "output_sha256": self.output_sha256,
            "attempts": [attempt.to_dict() for attempt in self.attempts],
        }


class PdfExportError(RuntimeError):
    def __init__(self, message: str, attempts: list[PdfExportAttempt] | None = None) -> None:
        self.attempts = tuple(attempts or ())
        detail = "; ".join(
            f"{attempt.provider}/{attempt.progid}: {attempt.error}"
            for attempt in self.attempts
            if attempt.error
        )
        super().__init__(f"{message}: {detail}" if detail else message)


def export_pdf(
    source_path: str | Path,
    output_path: str | Path,
    *,
    provider: str = "auto",
) -> PdfExportResult:
    """Export a local DOCX through Word or WPS without modifying the source."""
    if os.name != "nt":
        raise RuntimeError("PDF export through Word/WPS currently requires Windows")
    if provider not in {"auto", *PDF_PROVIDERS}:
        raise ValueError("PDF provider must be auto, word, or wps")

    source = Path(source_path).expanduser().resolve()
    output = Path(output_path).expanduser().resolve()
    if not source.is_file():
        raise FileNotFoundError(source)
    if source.suffix.lower() != ".docx":
        raise ValueError("PDF export source must be a .docx file")
    if output.suffix.lower() != ".pdf":
        raise ValueError("PDF export output must use the .pdf extension")
    output.parent.mkdir(parents=True, exist_ok=True)

    source_sha256 = _file_sha256(source)
    candidates = tuple(PDF_PROVIDERS) if provider == "auto" else (provider,)
    attempts: list[PdfExportAttempt] = []
    for candidate in candidates:
        definition = PDF_PROVIDERS[candidate]
        for progid in definition["progids"]:
            output.unlink(missing_ok=True)
            try:
                _export_with_com(source, output, progid)
                page_count = _validate_pdf(output)
            except Exception as exc:
                attempts.append(
                    PdfExportAttempt(
                        provider=candidate,
                        progid=progid,
                        succeeded=False,
                        error=_error_detail(exc),
                    )
                )
                output.unlink(missing_ok=True)
                if _file_sha256(source) != source_sha256:
                    raise PdfExportError(
                        "PDF export aborted because the source DOCX changed",
                        attempts,
                    ) from exc
                continue

            if _file_sha256(source) != source_sha256:
                output.unlink(missing_ok=True)
                attempts.append(
                    PdfExportAttempt(
                        provider=candidate,
                        progid=progid,
                        succeeded=False,
                        error="source DOCX changed during export",
                    )
                )
                raise PdfExportError(
                    "PDF export aborted because the source DOCX changed",
                    attempts,
                )
            attempts.append(
                PdfExportAttempt(
                    provider=candidate,
                    progid=progid,
                    succeeded=True,
                )
            )
            return PdfExportResult(
                path=output,
                provider=candidate,
                provider_label=str(definition["label"]),
                progid=progid,
                page_count=page_count,
                size_bytes=output.stat().st_size,
                source_sha256=source_sha256,
                output_sha256=_file_sha256(output),
                attempts=tuple(attempts),
            )

    raise PdfExportError("No local PDF provider succeeded", attempts)


def export_pdf_with_word(source_path: str | Path, output_path: str | Path) -> Path:
    """Backward-compatible Microsoft Word-only export entry point."""
    return export_pdf(source_path, output_path, provider="word").path


def export_pdf_with_wps(source_path: str | Path, output_path: str | Path) -> Path:
    """Export a DOCX to PDF through a local WPS Writer COM server."""
    return export_pdf(source_path, output_path, provider="wps").path


def _export_with_com(source: Path, output: Path, progid: str) -> None:
    script = r"""
$ErrorActionPreference = 'Stop'
$utf8 = New-Object System.Text.UTF8Encoding($false)
[Console]::OutputEncoding = $utf8
$OutputEncoding = $utf8
$source = $env:TT_AGENT_PDF_SOURCE
$output = $env:TT_AGENT_PDF_OUTPUT
$progid = $env:TT_AGENT_PDF_PROGID
if ([string]::IsNullOrWhiteSpace($source) -or
    [string]::IsNullOrWhiteSpace($output) -or
    [string]::IsNullOrWhiteSpace($progid)) {
    throw 'PDF source, output, or provider is missing'
}
$application = $null
$document = $null
try {
    $application = New-Object -ComObject $progid
    try { $application.Visible = $false } catch {}
    try { $application.DisplayAlerts = 0 } catch {}
    $document = $application.Documents.Open($source, $false, $true, $false)
    if ($null -eq $document) { throw "$progid could not open the source DOCX" }
    $document.ExportAsFixedFormat($output, 17)
}
finally {
    if ($null -ne $document) {
        try { $document.Close($false) } catch {}
        [void][Runtime.InteropServices.Marshal]::ReleaseComObject($document)
    }
    if ($null -ne $application) {
        try { $application.Quit() } catch {}
        [void][Runtime.InteropServices.Marshal]::ReleaseComObject($application)
    }
    [GC]::Collect()
    [GC]::WaitForPendingFinalizers()
}
"""
    environment = os.environ.copy()
    environment["TT_AGENT_PDF_SOURCE"] = str(source)
    environment["TT_AGENT_PDF_OUTPUT"] = str(output)
    environment["TT_AGENT_PDF_PROGID"] = progid
    result = subprocess.run(
        [
            "powershell",
            "-NoProfile",
            "-NonInteractive",
            "-Command",
            script,
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=120,
        check=False,
        env=environment,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    if result.returncode != 0:
        detail = _last_error_line(result.stderr or result.stdout)
        raise RuntimeError(detail)


def _validate_pdf(output: Path) -> int:
    if not output.is_file() or output.stat().st_size == 0:
        raise RuntimeError("output file was not created")
    with output.open("rb") as stream:
        if stream.read(5) != b"%PDF-":
            raise RuntimeError("output does not have a PDF header")
    try:
        reader = PdfReader(output)
        page_count = len(reader.pages)
        if page_count < 1:
            raise RuntimeError("output PDF has no pages")
        for page in reader.pages:
            if float(page.mediabox.width) <= 0 or float(page.mediabox.height) <= 0:
                raise RuntimeError("output PDF contains an invalid page box")
    except Exception as exc:
        if isinstance(exc, RuntimeError):
            raise
        raise RuntimeError(f"output PDF cannot be parsed: {_error_detail(exc)}") from exc
    return page_count


def _file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _last_error_line(value: str) -> str:
    lines = [line.strip() for line in value.splitlines() if line.strip()]
    return lines[-1] if lines else "unknown COM error"


def _error_detail(exc: Exception) -> str:
    detail = str(exc).strip()
    return detail or exc.__class__.__name__
