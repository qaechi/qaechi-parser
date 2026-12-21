# SPDX-FileCopyrightText: 2026 Taeyong Kang and qaechi-parser contributors
#
# SPDX-License-Identifier: Apache-2.0

"""Hidden runs in a Word file, taken out before mammoth reads it.

mammoth reads every run, including those Word hides. A run counts as hidden when its own
formatting, its character style or its paragraph's style says:

- `w:vanish` (Format > Font > Hidden), unless switched off with w:val="0"/"false"
- a font size under 1 pt (`w:sz` is in half points)
- white text (`w:color`) with no shading or highlight behind it: not on the run, not on the
  paragraph and not in the table cell (white text in a dark header cell is visible). Word can
  name a theme colour instead of a value, and then shows that one whatever the value says

Table styles and page colours are not read, so white text on a page whose background was
set to a dark colour would be counted as hidden. That layout is rare in business documents.
"""

from __future__ import annotations

import colorsys
import io
import zipfile
from typing import Any

from .hidden import Hidden, hex_is_white, tally
from .zipguard import read_part

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
DOCUMENT = "word/document.xml"
STYLES = "word/styles.xml"
THEME = "word/theme/theme1.xml"
SETTINGS = "word/settings.xml"
A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
# What a theme colour name means unless the document maps it otherwise (w:clrSchemeMapping).
THEME_SLOTS = {"background1": "lt1", "text1": "dk1", "background2": "lt2", "text2": "dk2",
               "light1": "lt1", "dark1": "dk1", "light2": "lt2", "dark2": "dk2",
               "hyperlink": "hlink", "followedHyperlink": "folHlink"}
MAPPED = {"bg1": "background1", "t1": "text1", "bg2": "background2", "t2": "text2"}
OFFICE_COLORS = {"lt1": "FFFFFF", "dk1": "000000"}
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


class _Theme:
    """The document's theme colours: slot (`lt1`, `accent1`) to RRGGBB."""

    def __init__(self, theme: Any | None, settings: Any | None):
        self.colors = dict(OFFICE_COLORS)
        self.slots = dict(THEME_SLOTS)
        scheme = next(theme.iter(f"{A}clrScheme"), None) if theme is not None else None
        for slot in scheme if scheme is not None else ():
            for color in slot:
                value = color.get("lastClr") or color.get("val") or ""
                if isinstance(slot.tag, str) and len(value) == 6:
                    self.colors[slot.tag.removeprefix(A)] = value
        mapping = (next(settings.iter(f"{W}clrSchemeMapping"), None)
                   if settings is not None else None)
        for key, name in MAPPED.items():
            target = mapping.get(f"{W}{key}") if mapping is not None else None
            if target in THEME_SLOTS:
                self.slots[name] = THEME_SLOTS[target]

    def value(self, el: Any, value: str, theme: str) -> str | None:
        """The colour in effect: the theme's (attribute `theme`, with its tint or shade) when
        one is named, else the plain value."""
        name = el.get(f"{W}{theme}Color" if theme == "theme" else f"{W}{theme}")
        base = self.colors.get(self.slots.get(name or "", name or ""))
        if base is None:
            return el.get(f"{W}{value}")
        try:
            r, g, b = (int(base[i:i + 2], 16) / 255 for i in (0, 2, 4))
            hue, light, sat = colorsys.rgb_to_hls(r, g, b)
            shade, tint = el.get(f"{W}{theme}Shade"), el.get(f"{W}{theme}Tint")
            if shade:
                light *= int(shade, 16) / 255
            if tint:
                part = int(tint, 16) / 255
                light = light * part + 1 - part
            return "".join(f"{round(v * 255):02X}" for v in colorsys.hls_to_rgb(hue, light, sat))
        except ValueError:
            return el.get(f"{W}{value}")


def _color(rpr: Any, theme: _Theme) -> str | None:
    color = rpr.find(f"{W}color") if rpr is not None else None
    return theme.value(color, "val", "theme") if color is not None else None


def _filled(ppr_or_rpr: Any, theme: _Theme) -> bool:
    if ppr_or_rpr is None:
        return False
    shd = ppr_or_rpr.find(f"{W}shd")
    if shd is not None:
        solid = (shd.get(f"{W}val") or "").lower() == "solid"  # the pattern colour covers the fill
        fill = (theme.value(shd, "color", "theme") if solid
                else theme.value(shd, "fill", "themeFill")) or ""
        if fill.lower() == "auto":
            fill = "000000" if solid else ""
        if fill and not hex_is_white(fill):
            return True
    hl = ppr_or_rpr.find(f"{W}highlight")
    return hl is not None and (hl.get(f"{W}val") or "none").lower() not in ("none", "white")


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


def _reason(run: Any, styles: _Styles, theme: _Theme) -> str | None:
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
    if hex_is_white(_first(props, lambda p: _color(p, theme))):
        cell = next((a for a in run.iterancestors() if a.tag == f"{W}tc"), None)
        tcpr = cell.find(f"{W}tcPr") if cell is not None else None
        if not any(_filled(p, theme) for p in (rpr, ppr, tcpr)):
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

        def part(name: str) -> Any | None:
            return _parse(read_part(zf, name, ".docx"), name) if name in names else None

        styles, theme = _Styles(part(STYLES)), _Theme(part(THEME), part(SETTINGS))
        reasons: list[str] = []
        doomed: list[Any] = []
        for run in doc.iter(f"{W}r"):
            reason = _reason(run, styles, theme)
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
