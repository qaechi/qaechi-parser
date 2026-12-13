# SPDX-FileCopyrightText: 2026 Taeyong Kang and qaechi-parser contributors
#
# SPDX-License-Identifier: Apache-2.0

"""Hidden runs in a Word file, taken out before mammoth reads it.

mammoth reads every run, including those Word hides. A run counts as hidden when its own
formatting, its character style or its paragraph's style says:

- `w:vanish` (Format > Font > Hidden), unless switched off with w:val="0"/"false"
- a font size under 1 pt (`w:sz` is in half points)
- white text (`w:color`) with no shading or highlight behind it: not on the run, not on the
  paragraph and not in the table cell (white text in a dark header cell is visible)

Table styles and page colours are not read, so white text on a page whose background was
set to a dark colour would be counted as hidden. That layout is rare in business documents.
"""

from __future__ import annotations

import io
import zipfile
from typing import Any

from .hidden import Hidden, hex_is_white, tally
from .zipguard import read_part

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
DOCUMENT = "word/document.xml"
STYLES = "word/styles.xml"
OFF = ("0", "false", "off")
MAX_STYLE_DEPTH = 10


def _parse(data: bytes, name: str) -> Any:
    from .hwpx import _parse_xml

    return _parse_xml(data, name, ".docx")


def _on(el: Any) -> bool | None:
    """A toggle property: True, False, or None when the element is absent."""
    if el is None:
        return None
    return (el.get(f"{W}val") or "true").lower() not in OFF


def _size(rpr: Any) -> int | None:
    sz = rpr.find(f"{W}sz") if rpr is not None else None
    value = sz.get(f"{W}val") if sz is not None else None
    return int(value) if value and value.isdigit() else None


def _color(rpr: Any) -> str | None:
    color = rpr.find(f"{W}color") if rpr is not None else None
    return color.get(f"{W}val") if color is not None else None


def _filled(ppr_or_rpr: Any) -> bool:
    if ppr_or_rpr is None:
        return False
    shd = ppr_or_rpr.find(f"{W}shd")
    fill = (shd.get(f"{W}fill") or "").lower() if shd is not None else ""
    if fill and fill != "auto" and not hex_is_white(fill):
        return True
    hl = ppr_or_rpr.find(f"{W}highlight")
    return hl is not None and (hl.get(f"{W}val") or "none").lower() != "none"


class _Styles:
    """Character and paragraph styles: the run properties each one sets, with basedOn."""

    def __init__(self, root: Any | None):
        self.rpr: dict[str, Any] = {}
        self.based: dict[str, str] = {}
        if root is None:
            return
        for style in root.iter(f"{W}style"):
            sid = style.get(f"{W}styleId")
            if not sid:
                continue
            self.rpr[sid] = style.find(f"{W}rPr")
            based = style.find(f"{W}basedOn")
            if based is not None and based.get(f"{W}val"):
                self.based[sid] = based.get(f"{W}val")

    def chain(self, sid: str | None) -> list[Any]:
        out: list[Any] = []
        seen: set[str] = set()
        while sid and sid not in seen and len(out) < MAX_STYLE_DEPTH:
            seen.add(sid)
            if self.rpr.get(sid) is not None:
                out.append(self.rpr[sid])
            sid = self.based.get(sid)
        return out


def _first(props: list[Any], get: Any) -> Any:
    for rpr in props:
        value = get(rpr)
        if value is not None:
            return value
    return None


def _reason(run: Any, styles: _Styles) -> str | None:
    rpr = run.find(f"{W}rPr")
    para = next((a for a in run.iterancestors() if a.tag == f"{W}p"), None)
    ppr = para.find(f"{W}pPr") if para is not None else None
    rstyle = rpr.find(f"{W}rStyle") if rpr is not None else None
    pstyle = ppr.find(f"{W}pStyle") if ppr is not None else None
    props = [p for p in (rpr,) if p is not None]
    props += styles.chain(rstyle.get(f"{W}val") if rstyle is not None else None)
    props += styles.chain(pstyle.get(f"{W}val") if pstyle is not None else None)

    if _first(props, lambda p: _on(p.find(f"{W}vanish"))):
        return "hidden_format"
    size = _first(props, _size)
    if size is not None and 0 < size < 2:
        return "tiny"
    if hex_is_white(_first(props, _color)):
        cell = next((a for a in run.iterancestors() if a.tag == f"{W}tc"), None)
        tcpr = cell.find(f"{W}tcPr") if cell is not None else None
        if not (_filled(rpr) or _filled(ppr) or _filled(tcpr)):
            return "white"
    return None


def strip_hidden(path: str, mode: str) -> tuple[bytes | None, list[Hidden]]:
    """With `drop`, the .docx bytes with hidden runs removed (None when nothing was hidden,
    so mammoth reads the file as it is). With `report`, only what was found."""
    from lxml import etree

    with zipfile.ZipFile(path) as zf:
        names = zf.namelist()
        if DOCUMENT not in names:
            return None, []
        doc = _parse(read_part(zf, DOCUMENT, ".docx"), DOCUMENT)
        styles = _Styles(_parse(read_part(zf, STYLES, ".docx"), STYLES)
                         if STYLES in names else None)
        reasons: list[str] = []
        doomed: list[Any] = []
        for run in doc.iter(f"{W}r"):
            reason = _reason(run, styles)
            if reason is None:
                continue
            chars = sum(len((t.text or "").strip()) for t in run.iter(f"{W}t"))
            if chars:
                reasons.extend([reason] * chars)
                doomed.append(run)
        found = tally(None, reasons)
        if mode != "drop" or not doomed:
            return None, found
        for run in doomed:
            run.getparent().remove(run)
        out = io.BytesIO()
        with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as dst:
            for info in zf.infolist():
                data = (etree.tostring(doc, xml_declaration=True, encoding="UTF-8",
                                       standalone=True)
                        if info.filename == DOCUMENT else read_part(zf, info.filename, ".docx"))
                dst.writestr(info, data)
    return out.getvalue(), found
