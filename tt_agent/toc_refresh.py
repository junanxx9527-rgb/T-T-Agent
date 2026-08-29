from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
from dataclasses import asdict, dataclass
from pathlib import Path

from docx import Document

from .pdf_export import PDF_PROVIDERS


@dataclass(frozen=True, slots=True)
class TocRefreshAttempt:
    provider: str
    progid: str
    succeeded: bool
    error: str | None = None


@dataclass(frozen=True, slots=True)
class TocRefreshResult:
    path: Path
    provider: str
    provider_label: str
    progid: str
    page_count: int
    toc_count: int
    source_sha256: str
    output_sha256: str
    non_toc_text_preserved: bool
    attempts: tuple[TocRefreshAttempt, ...]

    def to_dict(self) -> dict:
        payload = asdict(self)
        payload["path"] = str(self.path)
        payload["attempts"] = [asdict(item) for item in self.attempts]
        return payload


def refresh_toc_page_numbers(
    source_path: str | Path,
    output_path: str | Path,
    *,
    provider: str = "auto",
) -> TocRefreshResult:
    """Refresh only cached TOC page numbers in a new DOCX via Word or WPS."""
    if os.name != "nt":
        raise RuntimeError("TOC refresh through Word/WPS currently requires Windows")
    if provider not in {"auto", *PDF_PROVIDERS}:
        raise ValueError("TOC provider must be auto, word, or wps")

    source = Path(source_path).expanduser().resolve()
    output = Path(output_path).expanduser().resolve()
    if source == output:
        raise ValueError("TOC refresh must write a new DOCX")
    if not source.is_file() or source.suffix.lower() != ".docx":
        raise ValueError("TOC refresh source must be an existing .docx file")
    if output.suffix.lower() != ".docx":
        raise ValueError("TOC refresh output must use the .docx extension")

    output.parent.mkdir(parents=True, exist_ok=True)
    source_hash = _sha256(source)
    source_non_toc = _non_toc_text_sha256(source)
    candidates = tuple(PDF_PROVIDERS) if provider == "auto" else (provider,)
    attempts: list[TocRefreshAttempt] = []
    for candidate in candidates:
        definition = PDF_PROVIDERS[candidate]
        for progid in definition["progids"]:
            output.unlink(missing_ok=True)
            shutil.copy2(source, output)
            try:
                page_count, toc_count = _refresh_with_com(output, progid)
                if toc_count < 1:
                    raise RuntimeError("document has no table of contents")
                Document(output)
                if _sha256(source) != source_hash:
                    raise RuntimeError("source DOCX changed during TOC refresh")
                non_toc_preserved = _non_toc_text_sha256(output) == source_non_toc
                if not non_toc_preserved:
                    raise RuntimeError("non-TOC text changed during TOC refresh")
            except Exception as exc:
                attempts.append(
                    TocRefreshAttempt(candidate, progid, False, str(exc))
                )
                output.unlink(missing_ok=True)
                continue
            attempts.append(TocRefreshAttempt(candidate, progid, True))
            return TocRefreshResult(
                path=output,
                provider=candidate,
                provider_label=str(definition["label"]),
                progid=progid,
                page_count=page_count,
                toc_count=toc_count,
                source_sha256=source_hash,
                output_sha256=_sha256(output),
                non_toc_text_preserved=True,
                attempts=tuple(attempts),
            )
    detail = "; ".join(
        f"{item.provider}/{item.progid}: {item.error}"
        for item in attempts
        if item.error
    )
    raise RuntimeError(f"No local TOC provider succeeded: {detail}")


def _refresh_with_com(path: Path, progid: str) -> tuple[int, int]:
    script = r"""
$ErrorActionPreference = 'Stop'
$utf8 = New-Object System.Text.UTF8Encoding($false)
[Console]::OutputEncoding = $utf8
$OutputEncoding = $utf8
$path = $env:TT_AGENT_TOC_PATH
$progid = $env:TT_AGENT_TOC_PROGID
$application = $null
$document = $null
try {
    $application = New-Object -ComObject $progid
    try { $application.Visible = $false } catch {}
    try { $application.DisplayAlerts = 0 } catch {}
    $document = $application.Documents.Open($path, $false, $false, $false)
    if ($null -eq $document) { throw "$progid could not open the DOCX" }
    $document.Repaginate()
    $tocCount = $document.TablesOfContents.Count
    foreach ($toc in $document.TablesOfContents) {
        try { $toc.UpdatePageNumbers() | Out-Null }
        catch { $toc.Update() | Out-Null }
    }
    $document.Repaginate()
    $pages = $document.ComputeStatistics(2)
    $document.Save()
    [pscustomobject]@{ pages = $pages; toc_count = $tocCount } | ConvertTo-Json -Compress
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
    environment["TT_AGENT_TOC_PATH"] = str(path)
    environment["TT_AGENT_TOC_PROGID"] = progid
    result = subprocess.run(
        ["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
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
        raise RuntimeError((result.stderr or result.stdout).strip().splitlines()[-1])
    payload = json.loads(result.stdout.strip().splitlines()[-1])
    return int(payload["pages"]), int(payload["toc_count"])


def _non_toc_text_sha256(path: Path) -> str:
    document = Document(path)
    parts = [
        paragraph.text
        for paragraph in document.paragraphs
        if not (
            paragraph.style
            and paragraph.style.name.lower().replace(" ", "").startswith("toc")
        )
    ]
    for table in document.tables:
        for row in table.rows:
            for cell in row.cells:
                parts.extend(paragraph.text for paragraph in cell.paragraphs)
    return hashlib.sha256("\n".join(parts).encode("utf-8")).hexdigest()


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()
