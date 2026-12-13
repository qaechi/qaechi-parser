# SPDX-FileCopyrightText: 2026 Taeyong Kang and qaechi-parser contributors
#
# SPDX-License-Identifier: Apache-2.0

"""HWPX (Hancom Office, OWPML) to HTML, then the HTML rules.

An .hwpx file is a ZIP of XML parts: `Contents/content.hpf` lists the sections in order,
`Contents/section*.xml` holds the text and `Contents/header.xml` the paragraph formats.
Each section becomes HTML that `parse_html` reads, so tables, headings and layout tables
follow exactly the HTML rules:

- A paragraph formatted as an outline heading (개요 1..6) becomes h1..h6, so outline
  levels 1 and 2 start a new page, like Word's Heading 1 and 2.
- A new section and a page break (`pageBreak="1"`) also start a new page.
- Tables keep their merged cells (`cellSpan`) as colspan/rowspan.
- Footnotes and endnotes follow the paragraph that holds them as `[note: ...]`.
- Text boxes and picture captions are read as paragraphs. Hancom's generated picture
  descriptions ("그림입니다.") are not.
- Tracked changes: deleted text is left out, inserted text kept (as for Word).
- Headers, footers, memos and equations are not read; `notes` says so.
- List numbers and bullets are drawn by Hancom and are not in the file, so they are not
  in the text either.

HWP 5.0 binary files (.hwp) are not read; save them as HWPX in Hancom Office first.
"""

from __future__ import annotations

import re
import zipfile
from dataclasses import dataclass, field
from typing import Any

from ..errors import UnsupportedFormat
from .hidden import Hidden, hex_is_white, tally

MIMETYPE = b"application/hwp+zip"
# Zip-bomb limits: uncompressed size of one part, of the whole file, and the number of
# sections. A real document is far below all three.
MAX_PART_BYTES = 64 * 1024 * 1024
MAX_TOTAL_BYTES = 256 * 1024 * 1024
MAX_SECTIONS = 1000
# Compression ratio checked only for parts larger than RATIO_CHECK_BYTES; XML compresses
# 10-20x, a bomb thousands of times.
MAX_RATIO = 200
RATIO_CHECK_BYTES = 8 * 1024 * 1024

_SECTION = re.compile(r"Contents/section(\d+)\.xml")
SHAPES = {"pic", "rect", "ellipse", "polygon", "curve", "arc", "line", "container",
          "connectLine", "textart"}


@dataclass
class HwpxDoc:
    parts: list[str]  # HTML, one per section or page break
    notes: list[str] = field(default_factory=list)
    hidden: list[Hidden] = field(default_factory=list)


def _local(el: Any) -> str:
    tag = el.tag
    return tag.rsplit("}", 1)[-1] if isinstance(tag, str) else ""


def _parse_xml(data: bytes, name: str, kind: str = ".hwpx") -> Any:
    from lxml import etree

    parser = etree.XMLParser(resolve_entities=False, no_network=True, load_dtd=False,
                             huge_tree=False, remove_comments=True, remove_pis=True)
    try:
        root = etree.fromstring(data, parser=parser)
    except etree.XMLSyntaxError as exc:
        raise UnsupportedFormat(f"not a readable {kind} file: {name}: {exc}") from None
    info = root.getroottree().docinfo
    if info.doctype or info.internalDTD is not None:
        raise UnsupportedFormat(f"not a readable {kind} file: {name} has a DOCTYPE")
    return root


def _read(zf: zipfile.ZipFile, name: str, budget: list[int]) -> bytes:
    info = zf.getinfo(name)
    if info.file_size > MAX_PART_BYTES or info.file_size > budget[0]:
        raise UnsupportedFormat(f".hwpx part too large: {name}")
    if (info.file_size > RATIO_CHECK_BYTES
            and info.file_size > MAX_RATIO * max(info.compress_size, 1)):
        raise UnsupportedFormat(f".hwpx part compressed too far: {name}")
    with zf.open(info) as fh:
        data = fh.read(info.file_size + 1)
    if len(data) > info.file_size:  # the size in the directory was a lie
        raise UnsupportedFormat(f".hwpx part too large: {name}")
    budget[0] -= len(data)
    return data


def _sections(zf: zipfile.ZipFile, names: set[str], budget: list[int]) -> list[str]:
    """Section parts in reading order: the content.hpf spine, else by number."""
    if "Contents/content.hpf" in names:
        opf = _parse_xml(_read(zf, "Contents/content.hpf", budget), "content.hpf")
        hrefs = {i.get("id"): i.get("href") for i in opf.iter() if _local(i) == "item"}
        spine = [hrefs.get(r.get("idref")) for r in opf.iter() if _local(r) == "itemref"]
        found = [h for h in spine if h and _SECTION.fullmatch(h) and h in names]
        if found:
            return list(dict.fromkeys(found))
    numbered = [(int(m.group(1)), n) for n in names if (m := _SECTION.fullmatch(n))]
    return [n for _, n in sorted(numbered)]


def _outline_levels(header: Any) -> dict[str, int]:
    """paraPr id -> outline level (0 = 개요 1) for paragraph formats that are headings."""
    out: dict[str, int] = {}
    for pp in header.iter():
        if _local(pp) != "paraPr":
            continue
        heading = next((h for h in pp.iter() if _local(h) == "heading"), None)
        if heading is not None and heading.get("type") == "OUTLINE":
            level = heading.get("level", "0")
            if level.isdigit():
                out[pp.get("id")] = int(level)
    return out


def _filled_fills(header: Any) -> set[str]:
    """borderFill ids whose brush paints a colour that is not white (a cell or a character
    background). White text on one of them is visible."""
    out: set[str] = set()
    for bf in header.iter():
        if _local(bf) != "borderFill":
            continue
        for brush in bf.iter():
            if _local(brush) == "winBrush":
                face = (brush.get("faceColor") or "none").lower()
                if face not in ("none", "") and not hex_is_white(face):
                    out.add(bf.get("id"))
    return out


def _hidden_chars(header: Any, fills: set[str]) -> dict[str, str]:
    """charPr id -> why text in that format cannot be seen. `height` is in 1/100 pt.
    "white" means white with no shade or filled background of its own; a filled table cell
    can still make it visible, which the converter checks."""
    out: dict[str, str] = {}
    for cp in header.iter():
        if _local(cp) != "charPr" or cp.get("id") is None:
            continue
        height = cp.get("height", "")
        if height.isdigit() and 0 < int(height) < 100:
            out[cp.get("id")] = "tiny"
        elif hex_is_white(cp.get("textColor")):
            shade = (cp.get("shadeColor") or "none").lower()
            shaded = shade not in ("none", "") and not hex_is_white(shade)
            if not shaded and cp.get("borderFillIDRef") not in fills:
                out[cp.get("id")] = "white"
    return out


class _Converter:
    def __init__(self, outline: dict[str, int], hidden_chars: dict[str, str] | None = None,
                 fills: set[str] | None = None, mode: str = "keep"):
        from lxml import etree

        self.E = etree
        self.outline = outline
        self.deleted = False
        self.skipped: set[str] = set()
        self.deletions = False
        self.hidden_chars = hidden_chars or {}
        self.fills = fills or set()
        self.mode = mode
        self.filled_cells = 0  # depth of table cells with a coloured background
        self.hidden_reasons: list[str] = []

    def _run_hidden(self, run: Any) -> bool:
        """Count a hidden run's characters; True when its text should be left out."""
        if self.mode == "keep":
            return False
        reason = self.hidden_chars.get(run.get("charPrIDRef") or "")
        if reason is None or (reason == "white" and self.filled_cells):
            return False
        chars = sum(len("".join("".join(t.itertext()).split()))
                    for t in run if _local(t) == "t")
        self.hidden_reasons.extend([reason] * chars)
        return self.mode == "drop"

    # -- inline text ---------------------------------------------------------------
    def _text(self, t: Any, out: list[Any]) -> None:
        """hp:t content as strings and "\n" for line breaks, skipping tracked deletions."""
        if t.text and not self.deleted:
            out.append(t.text)
        for c in t:
            tag = _local(c)
            if tag == "deleteBegin":
                self.deleted = True
                self.deletions = True
            elif tag == "deleteEnd":
                self.deleted = False
            elif not self.deleted:
                if tag == "tab":
                    out.append("\t")
                elif tag == "lineBreak":
                    out.append("\n")
                elif tag in ("fwSpace", "nbSpace"):
                    out.append(" ")
                elif tag == "hyphen":
                    out.append("-")
            if c.tail and not self.deleted:
                out.append(c.tail)

    def _inline(self, tag: str, pieces: list[Any]) -> Any:
        el = self.E.Element(tag)
        last = None
        for piece in "".join(pieces).split("\n"):
            if last is None:
                el.text = piece
            else:
                last.tail = piece
            last = self.E.SubElement(el, "br")
        if last is not None:
            el.remove(last)
        return el

    # -- blocks --------------------------------------------------------------------
    def paragraph(self, p: Any, top: bool) -> list[Any]:
        """HTML blocks for one hp:p: its text, then tables, notes, captions in order."""
        level = self.outline.get(p.get("paraPrIDRef")) if top else None
        tag = f"h{min(level + 1, 6)}" if level is not None else "p"
        blocks: list[Any] = []
        after: list[Any] = []
        pieces: list[Any] = []

        def flush() -> None:
            if "".join(pieces).strip():
                blocks.append(self._inline(tag, pieces))
            pieces.clear()

        for run in p:
            if _local(run) != "run":
                continue
            drop_text = self._run_hidden(run)
            for c in run:
                kind = _local(c)
                if kind == "t":
                    if not drop_text:
                        self._text(c, pieces)
                elif kind == "tbl":
                    flush()
                    blocks.append(self.table(c))
                elif kind == "ctrl":
                    for k in c:
                        what = _local(k)
                        if what in ("header", "footer"):
                            self.skipped.add(what + "s")
                        elif what == "hiddenComment":
                            self.skipped.add("memos")
                        elif what in ("footNote", "endNote"):
                            after += self.notes(k)
                elif kind == "equation":
                    self.skipped.add("equations")
                elif kind in SHAPES:
                    after += self.shape_text(c)
        flush()
        return blocks + after

    def sublist(self, el: Any) -> list[Any]:
        out: list[Any] = []
        for sub in el:
            if _local(sub) == "subList":
                for p in sub:
                    if _local(p) == "p":
                        out += self.paragraph(p, top=False)
        return out

    def notes(self, note: Any) -> list[Any]:
        out = []
        for block in self.sublist(note):
            text = " ".join(" ".join(block.itertext()).split())
            if text:
                el = self.E.Element("p")
                el.text = f"[note: {text}]"
                out.append(el)
        return out

    def shape_text(self, shape: Any) -> list[Any]:
        """Captions and text boxes, nested shapes included; never Hancom's shapeComment."""
        out: list[Any] = []
        for el in shape.iter():
            if el is not shape and _local(el) in ("caption", "drawText"):
                out += self.sublist(el)
        return out

    def table(self, tbl: Any) -> Any:
        table = self.E.Element("table")
        for tr in tbl:
            if _local(tr) != "tr":
                continue
            row = self.E.SubElement(table, "tr")
            cells = [tc for tc in tr if _local(tc) == "tc"]

            def col(tc: Any) -> int:
                addr = next((a for a in tc if _local(a) == "cellAddr"), None)
                value = addr.get("colAddr", "") if addr is not None else ""
                return int(value) if value.isdigit() else 0

            for tc in sorted(cells, key=col):
                td = self.E.SubElement(row, "td")
                span = next((s for s in tc if _local(s) == "cellSpan"), None)
                if span is not None:
                    for attr, name in (("colSpan", "colspan"), ("rowSpan", "rowspan")):
                        if span.get(attr, "1") not in ("", "1"):
                            td.set(name, span.get(attr))
                filled = tc.get("borderFillIDRef") in self.fills
                self.filled_cells += filled
                for block in self.sublist(tc):
                    td.append(block)
                self.filled_cells -= filled
        return table


def read_hwpx(path: str, hidden: str = "keep") -> HwpxDoc:
    from lxml import etree

    try:
        zf = zipfile.ZipFile(path)
    except (zipfile.BadZipFile, OSError) as exc:
        raise UnsupportedFormat(f"not a readable .hwpx file: {exc}") from None
    with zf:
        names = set(zf.namelist())
        budget = [MAX_TOTAL_BYTES]
        if "mimetype" not in names or _read(zf, "mimetype", budget).strip() != MIMETYPE:
            raise UnsupportedFormat("not a readable .hwpx file: no application/hwp+zip mimetype")
        if "META-INF/manifest.xml" in names:
            manifest = _read(zf, "META-INF/manifest.xml", budget)
            if b"encryption-data" in manifest:
                raise UnsupportedFormat("password-protected .hwpx files are not supported")
        sections = _sections(zf, names, budget)
        if not sections:
            raise UnsupportedFormat("not a readable .hwpx file: no Contents/section*.xml")
        if len(sections) > MAX_SECTIONS:
            raise UnsupportedFormat(f".hwpx file has more than {MAX_SECTIONS} sections")
        outline: dict[str, int] = {}
        fills: set[str] = set()
        hidden_chars: dict[str, str] = {}
        if "Contents/header.xml" in names:
            header = _parse_xml(_read(zf, "Contents/header.xml", budget), "header.xml")
            outline = _outline_levels(header)
            if hidden != "keep":
                fills = _filled_fills(header)
                hidden_chars = _hidden_chars(header, fills)
        conv = _Converter(outline, hidden_chars, fills, hidden)
        parts: list[str] = []
        for name in sections:
            root = _parse_xml(_read(zf, name, budget), name)
            body = etree.Element("body")
            for p in root:
                if _local(p) != "p":
                    continue
                if p.get("pageBreak") == "1" and len(body):
                    parts.append(etree.tostring(body, encoding="unicode", method="html"))
                    body = etree.Element("body")
                for block in conv.paragraph(p, top=True):
                    body.append(block)
            parts.append(etree.tostring(body, encoding="unicode", method="html"))
    notes = []
    if conv.skipped:
        order = ["headers", "footers", "memos", "equations"]
        notes.append(f"hwpx: {', '.join(s for s in order if s in conv.skipped)} not read")
    if conv.deletions:
        notes.append("hwpx: tracked deletions left out")
    return HwpxDoc(parts=parts, notes=notes, hidden=tally(None, conv.hidden_reasons))
