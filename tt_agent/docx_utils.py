from __future__ import annotations

import hashlib
import json
from typing import Any, Iterable

from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml.ns import qn
from docx.shared import Length
from docx.shared import RGBColor


ALIGNMENT_TO_NAME = {
    WD_ALIGN_PARAGRAPH.LEFT: "left",
    WD_ALIGN_PARAGRAPH.CENTER: "center",
    WD_ALIGN_PARAGRAPH.RIGHT: "right",
    WD_ALIGN_PARAGRAPH.JUSTIFY: "justify",
    WD_ALIGN_PARAGRAPH.DISTRIBUTE: "distribute",
}
NAME_TO_ALIGNMENT = {value: key for key, value in ALIGNMENT_TO_NAME.items()}


def style_chain(style: Any) -> Iterable[Any]:
    current = style
    visited: set[int] = set()
    while current is not None and id(current) not in visited:
        visited.add(id(current))
        yield current
        current = current.base_style


def effective_run_value(run: Any, attribute: str) -> Any:
    direct = getattr(run.font, attribute)
    if direct is not None:
        return direct
    for style in run_style_chain(run):
        value = getattr(style.font, attribute)
        if value is not None:
            return value
    return None


def run_style_chain(run: Any) -> Iterable[Any]:
    seen: set[int] = set()
    for root in (run.style, run._parent.style):
        if root is None:
            continue
        for style in style_chain(root):
            if id(style) in seen:
                continue
            seen.add(id(style))
            yield style


def _font_name_from_element(element: Any, key: str) -> str | None:
    r_pr = element.rPr
    if r_pr is None or r_pr.rFonts is None:
        return None
    return r_pr.rFonts.get(qn(key))


def effective_font_name(run: Any, east_asia: bool = False) -> str | None:
    key = "w:eastAsia" if east_asia else "w:ascii"
    direct = _font_name_from_element(run._element, key)
    if direct:
        return direct
    if not east_asia and run.font.name:
        return run.font.name
    for style in run_style_chain(run):
        name = _font_name_from_element(style._element, key)
        if name:
            return name
        if not east_asia and style.font.name:
            return style.font.name
    return None


def set_font_name(run: Any, name: str, east_asia: bool = False) -> None:
    r_pr = run._element.get_or_add_rPr()
    r_fonts = r_pr.get_or_add_rFonts()
    if east_asia:
        r_fonts.set(qn("w:eastAsia"), name)
    else:
        r_fonts.set(qn("w:ascii"), name)
        r_fonts.set(qn("w:hAnsi"), name)
        run.font.name = name


def effective_font_color_hex(run: Any) -> str:
    fonts = [run.font]
    fonts.extend(style.font for style in run_style_chain(run))
    for font in fonts:
        if font.color.rgb is not None:
            return str(font.color.rgb).upper()
        if font.color.theme_color is not None:
            return f"theme:{font.color.theme_color}"
    return "000000"


def set_font_color_hex(run: Any, value: str) -> None:
    run.font.color.rgb = RGBColor.from_string(value.upper())


def effective_paragraph_value(paragraph: Any, attribute: str) -> Any:
    direct = getattr(paragraph.paragraph_format, attribute)
    if direct is not None:
        return direct
    for style in style_chain(paragraph.style):
        value = getattr(style.paragraph_format, attribute)
        if value is not None:
            return value
    return None


def has_visible_paragraph_borders(paragraph: Any) -> bool:
    sides = ("top", "left", "bottom", "right", "between", "bar")
    p_prs = [paragraph._p.pPr]
    p_prs.extend(style._element.pPr for style in style_chain(paragraph.style))
    resolved: dict[str, bool] = {}
    for p_pr in p_prs:
        if p_pr is None:
            continue
        p_bdr = p_pr.find(qn("w:pBdr"))
        if p_bdr is None:
            continue
        for side in sides:
            if side in resolved:
                continue
            element = p_bdr.find(qn(f"w:{side}"))
            if element is not None:
                resolved[side] = element.get(qn("w:val")) not in {None, "nil", "none"}
    return any(resolved.values())


def remove_paragraph_borders(paragraph: Any) -> None:
    p_pr = paragraph._p.get_or_add_pPr()
    p_bdr = p_pr.find(qn("w:pBdr"))
    if p_bdr is None:
        from docx.oxml import OxmlElement

        p_bdr = OxmlElement("w:pBdr")
        p_pr.append(p_bdr)
    for side in ("top", "left", "bottom", "right", "between", "bar"):
        element = p_bdr.find(qn(f"w:{side}"))
        if element is None:
            from docx.oxml import OxmlElement

            element = OxmlElement(f"w:{side}")
            p_bdr.append(element)
        element.set(qn("w:val"), "nil")


def alignment_name(value: Any) -> str | None:
    return ALIGNMENT_TO_NAME.get(value)


def points(value: Length | None) -> float | None:
    return None if value is None else round(value.pt, 2)


def centimeters(value: Length | None) -> float | None:
    return None if value is None else round(value.cm, 2)


def approximately_equal(actual: float | None, expected: float, tolerance: float) -> bool:
    return actual is not None and abs(actual - expected) <= tolerance


def document_text(document: Any) -> str:
    parts = [paragraph.text for paragraph in document.paragraphs]
    for table in document.tables:
        for row in table.rows:
            for cell in row.cells:
                parts.extend(paragraph.text for paragraph in cell.paragraphs)
    return "\n".join(parts)


def document_content_fingerprint(document: Any) -> str:
    content_types = (
        "wordprocessingml.document.main+xml",
        "wordprocessingml.header+xml",
        "wordprocessingml.footer+xml",
        "wordprocessingml.footnotes+xml",
        "wordprocessingml.endnotes+xml",
        "wordprocessingml.comments+xml",
    )
    text_tags = {
        qn("w:t"),
        qn("m:t"),
        qn("w:instrText"),
        qn("w:delText"),
    }
    marker_tags = {
        qn("w:p"),
        qn("w:tbl"),
        qn("w:tr"),
        qn("w:tc"),
        qn("w:tab"),
        qn("w:br"),
        qn("w:cr"),
        qn("w:drawing"),
        qn("w:pict"),
        qn("w:hyperlink"),
        qn("w:fldChar"),
        qn("m:oMath"),
        qn("m:oMathPara"),
    }
    tokens: list[tuple[str, str, str]] = []
    binaries: list[tuple[str, str]] = []
    for part in document.part.package.parts:
        content_type = part.content_type
        part_name = str(part.partname)
        if any(content_type.endswith(suffix) for suffix in content_types):
            root = getattr(part, "_element", None)
            if root is None:
                continue
            for element in root.iter():
                if element.tag in text_tags:
                    tokens.append((part_name, element.tag, element.text or ""))
                elif element.tag in marker_tags:
                    # A w:tab inside w:pPr/w:tabs defines a paragraph tab stop and
                    # is formatting, while a w:tab inside a run is an actual text
                    # tab and must remain protected by the content fingerprint.
                    if (
                        element.tag == qn("w:tab")
                        and element.getparent() is not None
                        and element.getparent().tag == qn("w:tabs")
                    ):
                        continue
                    detail = ""
                    if element.tag == qn("w:fldChar"):
                        detail = element.get(qn("w:fldCharType"), "")
                    elif element.tag == qn("w:br"):
                        detail = element.get(qn("w:type"), "")
                    tokens.append((part_name, element.tag, detail))
        elif content_type.startswith("image/") or "oleObject" in content_type:
            binaries.append((part_name, hashlib.sha256(part.blob).hexdigest()))
    payload = json.dumps(
        {"tokens": tokens, "binaries": sorted(binaries)},
        ensure_ascii=False,
        separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()
