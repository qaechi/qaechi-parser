# SPDX-FileCopyrightText: 2026 Taeyong Kang and qaechi-parser contributors
#
# SPDX-License-Identifier: Apache-2.0

"""HTML, XHTML and MHTML loader.

The parser reads a file that is already stored; it never fetches a URL. A page is a heading
section: `h1` and `h2` start a new one, and whatever comes before the first of them is
section 1. Each section remembers where it starts in the document (`#anchor` when an id is
there, else a CSS path), so a value can be linked back to its place on the web page.

Rules (the README "Parsing rules" section lists them for users):

- Dropped: script, style, noscript, template, svg, iframe and other embedded content,
  `[hidden]`, `[aria-hidden=true]`, `display:none`.
- Main content (QAECHI_HTML_MAIN=auto, the default): navigation, banners, sidebars and page
  headers and footers are left out. With the `html` extra the main block is found from
  trafilatura's text; without it, from `main`, `article` and the usual content ids.
  `off` reads everything.
- Headings become `#` lines, tables `| a | b |` rows with a header separator (colspan and
  rowspan copy the value so columns line up), lists `- item` / `1. item`, definition lists
  `term: description`, images `[image: alt]`. Link URLs are not written.
- A table used for layout (role=presentation, or cells holding headings, lists or other
  tables) is read as ordinary blocks, so the inner tables still become rows.
- JSON-LD blocks are not text: they are returned in `payload.structuredData` as they are.
"""

from __future__ import annotations

import codecs
import email
import email.policy
import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

from ..errors import UnsupportedFormat
from .hidden import WHITE, Hidden, tally

HtmlMain = Literal["auto", "off"]
HTML_EXTENSIONS = (".html", ".htm", ".xhtml")
MHTML_EXTENSIONS = (".mhtml", ".mht")
# h1 and h2 start a new page (section).
SPLIT_LEVEL = 2
MAX_LOCATOR = 500
# Note it when main-content selection kept less than this share of the page text.
LOW_MAIN_SHARE = 0.05
MAX_COLSPAN = 100
MAX_ROWSPAN = 1000

DROP_TAGS = {"script", "style", "noscript", "template", "svg", "math", "iframe", "frame",
             "frameset", "object", "embed", "canvas", "audio", "video", "map", "head",
             "button", "select", "input", "textarea", "dialog"}
HEADINGS = {"h1": 1, "h2": 2, "h3": 3, "h4": 4, "h5": 5, "h6": 6}
BLOCKS = {"address", "article", "aside", "blockquote", "body", "center", "details", "dialog",
          "div", "fieldset", "figcaption", "figure", "footer", "form", "header", "hgroup",
          "html", "legend", "main", "nav", "p", "section", "summary", "caption"}
CHROME_ROLES = {"navigation", "banner", "contentinfo", "complementary", "search", "menubar",
                "toolbar", "alert", "dialog"}
# class / id words that mark page chrome. Matched as whole words of a class or id.
CHROME_WORDS = {"nav", "navbar", "navigation", "gnb", "lnb", "snb", "breadcrumb",
                "breadcrumbs", "cookie", "cookies", "consent", "gdpr", "advert",
                "advertisement", "ads", "ad", "sponsor", "sponsored", "skip", "skipnav",
                "skiptocontent", "sidebar", "quickmenu", "share", "sns", "social", "popup",
                "modal", "toolbar", "banner", "footer", "header", "topbar", "sitemap"}
# Words that only mark chrome at page level: an article's own header holds its title.
PAGE_ONLY_WORDS = {"header", "footer", "banner", "topbar"}
CONTENT_IDS = ("content", "contents", "main", "main-content", "maincontent", "container_content",
               "sub_content", "subcontent", "article", "board_view")


@dataclass
class HtmlDoc:
    sections: list[tuple[str | None, str]]  # (locator, text)
    notes: list[str] = field(default_factory=list)
    structured: list[Any] = field(default_factory=list)
    hidden: list[Hidden] = field(default_factory=list)


# --- bytes to text --------------------------------------------------------------------

_META_CHARSET = re.compile(rb"""<meta[^>]+charset\s*=\s*["']?\s*([A-Za-z0-9_.:-]+)""", re.I)
_XML_DECL = re.compile(r"^\s*<\?xml[^>]*\?>", re.I)
# Labels browsers read as a wider encoding (WHATWG Encoding Standard).
_WIDER = {"euc-kr": "cp949", "euckr": "cp949", "ks_c_5601-1987": "cp949", "ksc5601": "cp949",
          "x-windows-949": "cp949", "iso-8859-1": "cp1252", "latin1": "cp1252",
          "us-ascii": "cp1252", "ascii": "cp1252", "gb2312": "gb18030", "gbk": "gb18030",
          "shift_jis": "cp932", "sjis": "cp932"}


def _codec(label: str | None) -> str | None:
    if not label:
        return None
    label = label.strip().strip("\"'").lower()
    label = _WIDER.get(label, label)
    try:
        return codecs.lookup(label).name
    except LookupError:
        return None


def _charset_of(content_type: str | None) -> str | None:
    match = re.search(r"charset\s*=\s*\"?([^\s;\"]+)", content_type or "", re.I)
    return match.group(1) if match else None


def decode(raw: bytes, declared: str | None = None) -> str:
    """BOM, then `<meta charset>`, then the declared Content-Type charset, then a guess."""
    for bom, name in ((codecs.BOM_UTF8, "utf-8"), (codecs.BOM_UTF16_LE, "utf-16-le"),
                      (codecs.BOM_UTF16_BE, "utf-16-be")):
        if raw.startswith(bom):
            return raw[len(bom):].decode(name, errors="replace")
    candidates: list[str | None] = []
    meta = _META_CHARSET.search(raw[:8192])
    candidates.append(_codec(meta.group(1).decode("ascii", "ignore")) if meta else None)
    candidates.append(_codec(declared))
    for name in candidates:
        if name:
            try:
                return raw.decode(name)
            except UnicodeDecodeError:
                continue  # a wrong declaration is common; fall through to the guess
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        pass
    try:
        from charset_normalizer import from_bytes

        best = from_bytes(raw).best()
        if best is not None:
            return str(best)
    except ImportError:
        pass
    return raw.decode("cp1252", errors="replace")


def _sidecar_content_type(path: str) -> str | None:
    """A crawler snapshot may sit next to `<name>.meta.json` holding the response headers."""
    meta = Path(path + ".meta.json")
    if not meta.is_file():
        meta = Path(path).with_suffix(".meta.json")
    if not meta.is_file():
        return None
    try:
        data = json.loads(meta.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    value = data.get("contentType") if isinstance(data, dict) else None
    return value if isinstance(value, str) else None


def read_mhtml(raw: bytes) -> tuple[bytes, str | None]:
    """The first text/html part of a saved web page, and its declared charset."""
    msg = email.message_from_bytes(raw, policy=email.policy.compat32)
    for part in msg.walk():
        if part.get_content_type() == "text/html":
            body = part.get_payload(decode=True)
            if isinstance(body, bytes):
                return body, part.get_content_charset()
    raise UnsupportedFormat("MHTML file has no text/html part")


# --- tree helpers ---------------------------------------------------------------------

def _tag(el: Any) -> str:
    tag = el.tag
    if not isinstance(tag, str):
        return ""  # comment or processing instruction
    return tag.rsplit("}", 1)[-1].lower()


def _words(el: Any) -> set[str]:
    raw = f"{el.get('class') or ''} {el.get('id') or ''}".lower()
    words: set[str] = set()
    for token in raw.split():
        words.add(token)
        words.update(w for w in re.split(r"[-_]", token) if w)
    return words


def _hidden(el: Any) -> bool:
    if el.get("hidden") is not None or (el.get("aria-hidden") or "").lower() == "true":
        return True
    style = (el.get("style") or "").replace(" ", "").lower()
    return "display:none" in style or "visibility:hidden" in style


_STYLE_DECL = re.compile(r"([a-z-]+)\s*:\s*([^;]+)")
_LENGTH = re.compile(r"^(-?\d*\.?\d+)\s*(px|pt|em|rem|%)?$")
FAR_OFF_PX = 999


def _style(el: Any) -> dict[str, str]:
    return {k: v.strip().lower() for k, v in _STYLE_DECL.findall((el.get("style") or "").lower())}


def _length(value: str | None) -> tuple[float, str] | None:
    m = _LENGTH.match((value or "").replace("!important", "").strip())
    return (float(m.group(1)), m.group(2) or "px") if m else None


_NAMED = {"white": "ffffff", "snow": "fffafa", "ivory": "fffff0", "ghostwhite": "f8f8ff",
          "floralwhite": "fffaf0", "mintcream": "f5fffa", "azure": "f0ffff", "black": "000000", "transparent": "00000000"}
_HEX = re.compile(r"^#([0-9a-f]{3,4}|[0-9a-f]{6}|[0-9a-f]{8})$")
_RGB = re.compile(r"^rgba?\(([^)]*)\)$")
_PAINT = re.compile(r"background|bgcolor", re.I)
NO_FILL = ("", "transparent", "none", "inherit", "initial", "unset")


def _color(value: str | None) -> tuple[int, int, int, float] | None:
    """A CSS colour as red, green, blue (0..255) and opacity. None for what is not read."""
    v = (value or "").replace("!important", "").strip().lower()
    v = f"#{_NAMED[v]}" if v in _NAMED else v
    if m := _HEX.match(v):
        h = m.group(1)
        h = "".join(c * 2 for c in h) if len(h) < 6 else h
        return (int(h[:2], 16), int(h[2:4], 16), int(h[4:6], 16),
                int(h[6:], 16) / 255 if len(h) == 8 else 1.0)
    if m := _RGB.match(v):
        parts = re.split(r"[\s,/]+", m.group(1).strip())
        try:
            r, g, b = (round(float(p.rstrip("%")) * (2.55 if p.endswith("%") else 1))
                       for p in parts[:3])
            alpha = (float(parts[3].rstrip("%")) / (100 if parts[3].endswith("%") else 1)
                     if len(parts) > 3 else 1.0)
        except (ValueError, IndexError):
            return None
        return (r, g, b, alpha)
    return None


def _white(color: tuple[int, int, int, float] | None) -> bool:
    return color is not None and all(v >= WHITE * 255 for v in color[:3])


def _concealed(el: Any) -> str | None:
    """Inline styles that hide an element and everything in it while it stays in the page: the
    tricks a `display:none` check misses. Class-based styles in a stylesheet are not read."""
    style = _style(el)
    if not style:
        return None
    opacity = _length(style.get("opacity"))
    if opacity is not None and opacity[0] == 0:
        return "invisible"
    if "hidden" in style.get("overflow", "") or "clip" in style.get("overflow", ""):
        for side in ("height", "max-height", "width", "max-width"):
            size = _length(style.get(side))
            if size is not None and size[0] == 0:
                return "invisible"
    if _clipped_away(style):
        return "invisible"
    if re.search(r"scale[xy]?\(\s*0*\.?0*\s*[,)]", style.get("transform", "")):
        return "invisible"
    indent = _length(style.get("text-indent"))
    if indent is not None and indent[0] <= -FAR_OFF_PX:
        return "off_page"
    if style.get("position") in ("absolute", "fixed"):
        for side in ("left", "top"):
            offset = _length(style.get(side))
            if offset is not None and offset[0] <= -FAR_OFF_PX:
                return "off_page"
    return None


def _clipped_away(style: dict[str, str]) -> bool:
    path = style.get("clip-path", "")
    if m := re.match(r"inset\(\s*([\d.]+)%\s*\)", path):
        return float(m.group(1)) >= 50
    if re.match(r"(circle|ellipse)\(\s*0(px|%)?[\s)]", path):
        return True
    if style.get("position") in ("absolute", "fixed") and (
            m := re.match(r"rect\(([^)]*)\)", style.get("clip", ""))):
        sides = [_length(v) for v in re.split(r"[\s,]+", m.group(1).strip())]
        if len(sides) == 4 and all(sides):
            top, right, bottom, left = (s[0] for s in sides if s)
            return right <= left or bottom <= top
    return False


@dataclass(frozen=True)
class _Look:
    """What an element's own text looks like, from inline styles and the old attributes."""

    color: tuple[int, int, int, float] | None = None
    # White until something says otherwise; None when it cannot be told (a picture, a gradient,
    # a colour this module does not read).
    behind: tuple[int, int, int, float] | None = (255, 255, 255, 1.0)
    assumed: bool = True        # no element has set what is behind
    tiny: bool = False

    def inside(self, el: Any) -> _Look:
        style = _style(el)
        color, behind, assumed, tiny = self.color, self.behind, self.assumed, self.tiny
        own = style.get("color") or (el.get("color") if _tag(el) == "font" else None)
        if own and own.strip() != "inherit":
            color = _color(own)
        fill = (style.get("background") or style.get("background-color") or el.get("bgcolor")
                or "").replace("!important", "").strip()
        if style.get("background-image", "none") != "none" or el.get("background"):
            behind, assumed = None, False
        elif fill.lower() not in NO_FILL:
            behind, assumed = _color(fill), False
            if behind is not None and behind[3] < 1:
                behind = None
        size = _length(style.get("font-size"))
        if size is not None:
            relative = size[1] in ("em", "%")
            tiny = size[0] < (0.01 if size[1] == "rem" or relative else 1) or (tiny and relative)
        return _Look(color, behind, assumed, tiny)

    def reason(self) -> str | None:
        if self.tiny:
            return "tiny"
        if self.color is None:
            return None
        if self.behind is None:  # letters cut out of a gradient are "transparent" too
            return None
        if self.color[3] == 0:
            return "invisible"
        if self.color[:3] == self.behind[:3] and not self.assumed:
            return "invisible"
        return "white" if _white(self.color) and _white(self.behind) else None


def _styled_elsewhere(root: Any) -> bool:
    """A stylesheet may paint backgrounds, so white text can be on anything."""
    for el in root.iter():
        if _tag(el) == "link" and "stylesheet" in (el.get("rel") or "").lower():
            return True
        if _tag(el) == "style" and _PAINT.search(el.text or ""):
            return True
    return False


def _conceal(root: Any, mode: str, styled_elsewhere: bool = False) -> list[Hidden]:
    """Find (and with `drop`, remove) text no one can see. A concealed element goes with all
    it contains; colour and size are judged text by text, since an inner element can set its
    own and be read."""
    if mode == "keep":
        return []
    reasons: list[str] = []
    doomed: list[Any] = []

    def judge(text: str | None, look: _Look) -> str | None:
        reason = look.reason() if text and not text.isspace() else None
        # White on an assumed white page: only when no stylesheet can say otherwise.
        if reason == "white" and styled_elsewhere and look.assumed:
            reason = None
        if reason:
            reasons.extend([reason] * len("".join((text or "").split())))
        return reason

    stack = [(root, _Look())]
    while stack:
        el, outer = stack.pop()
        if not _tag(el):
            continue
        reason = _concealed(el)
        if reason:
            chars = len("".join(el.text_content().split()))
            if chars:
                reasons.extend([reason] * chars)
                doomed.append(el)
            continue
        look = outer.inside(el)
        if judge(el.text, look) and mode == "drop":
            el.text = " "
        for child in el:
            if judge(child.tail, look) and mode == "drop":
                child.tail = " "
            stack.append((child, look))
    if mode == "drop":
        for el in doomed:
            _remove(el)
    return tally(None, reasons)


def _one_line(text: str) -> str:
    return " ".join(text.split())


def _remove(el: Any) -> None:
    """Remove an element and its content, keeping the text that follows it."""
    parent = el.getparent()
    if parent is None:
        return
    tail = el.tail
    prev = el.getprevious()
    if tail:
        if prev is not None:
            prev.tail = (prev.tail or "") + tail
        else:
            parent.text = (parent.text or "") + tail
    parent.remove(el)


def _contains_heading_or_main(el: Any) -> bool:
    for child in el.iter():
        tag = _tag(child)
        if tag in ("h1", "main", "article") or (child.get("role") or "").lower() == "main":
            return True
    return False


def css_path(el: Any) -> str:
    parts: list[str] = []
    node = el
    while node is not None and _tag(node) not in ("", "html"):
        tag = _tag(node)
        parent = node.getparent()
        if parent is None:
            parts.append(tag)
            break
        same = [s for s in parent if _tag(s) == tag]
        parts.append(f"{tag}:nth-of-type({same.index(node) + 1})" if len(same) > 1 else tag)
        node = parent
    return " > ".join(reversed(parts))


def locator_of(el: Any) -> str | None:
    """`#id` of the heading (or an anchor inside it, or a section it opens), else a CSS path."""
    for node in (el, *el.iterdescendants()):
        if not _tag(node):
            continue
        ident = node.get("id") or (node.get("name") if _tag(node) == "a" else None)
        if ident:
            return f"#{ident}"[:MAX_LOCATOR]
    parent = el.getparent()
    if parent is not None and _tag(parent) in ("section", "article") and parent.get("id"):
        first = next((c for c in parent if _tag(c)), None)
        if first is el:
            return f"#{parent.get('id')}"[:MAX_LOCATOR]
    path = css_path(el)
    return path if len(path) <= MAX_LOCATOR else None


# --- main content ---------------------------------------------------------------------

def _clean(root: Any) -> list[Any]:
    """Drop what is never text. Returns the JSON-LD blocks found on the way."""
    structured: list[Any] = []
    for script in root.iter("script"):
        if (script.get("type") or "").lower() == "application/ld+json" and script.text:
            try:
                structured.append(json.loads(script.text))
            except ValueError:
                pass
    doomed = [el for el in root.iter() if _tag(el) == "" or _tag(el) in DROP_TAGS
              or (_tag(el) and _hidden(el))]
    for el in doomed:
        _remove(el)
    return structured


def _strip_chrome(container: Any, page_level: bool) -> None:
    doomed = []
    for el in container.iterdescendants():
        tag = _tag(el)
        if not tag:
            continue
        role = (el.get("role") or "").lower()
        words = _words(el) & CHROME_WORDS
        if not page_level:
            words -= PAGE_ONLY_WORDS
        chrome = (tag in ("nav", "aside") or role in CHROME_ROLES or bool(words)
                  or (page_level and tag in ("header", "footer")))
        if chrome and not _contains_heading_or_main(el):
            doomed.append(el)
    for el in doomed:
        if el.getparent() is not None and any(a is container for a in el.iterancestors()):
            _remove(el)


def _norm(text: str) -> str:
    return re.sub(r"\s+", "", text)


def _by_extractor(body: Any, html_text: str) -> Any | None:
    """The deepest block holding at least 90% of the lines trafilatura calls main text."""
    try:
        import trafilatura
    except ImportError:
        return None
    extracted = trafilatura.extract(html_text, include_tables=True, include_comments=False,
                                    include_links=False, favor_recall=True)
    lines = [_norm(line) for line in (extracted or "").splitlines()]
    lines = [line for line in lines if len(line) >= 10]
    if not lines:
        return None
    best = None
    need = sum(map(len, lines)) * 0.5
    for el in body.iter("main", "article", "section", "div", "td"):
        text = _norm(el.text_content())
        if len(text) < need:
            continue
        hit = sum(1 for line in lines if line in text)
        # Document order: keep a match only when it sits inside the one found before.
        if hit >= 0.9 * len(lines) and (best is None or any(a is best for a in el.iterancestors())):
            best = el
    return best


def _by_markup(body: Any) -> Any | None:
    for query in (lambda: [e for e in body.iter("main")],
                  lambda: [e for e in body.iter() if (e.get("role") or "").lower() == "main"],
                  lambda: [e for e in body.iter("article")],
                  lambda: [e for e in body.iter() if _tag(e) and (e.get("id") or "").lower()
                           in CONTENT_IDS]):
        found = query()
        if len(found) == 1:
            return found[0]
    return None


def main_block(body: Any, html_text: str) -> Any:
    # Not `or`: an lxml element without children is falsy.
    for block in (_by_extractor(body, html_text), _by_markup(body)):
        if block is not None:
            return block
    return body


# --- tree to text ---------------------------------------------------------------------

class _Writer:
    def __init__(self, split_level: int = SPLIT_LEVEL) -> None:
        self.split_level = split_level
        self.sections: list[tuple[str | None, list[str]]] = [(None, [])]
        self.inline: list[str] = []
        self.prefix: str | None = None  # list marker for the next line
        self.indent = ""

    # output
    def line(self, text: str) -> None:
        if not text:
            return
        if self.prefix is not None:
            text, self.prefix = self.prefix + text, None
        elif self.indent:
            text = self.indent + text
        self.sections[-1][1].append(text)

    def flush(self) -> None:
        if self.inline:
            self.line(_one_line("".join(self.inline)))
            self.inline = []

    # walking
    def walk(self, el: Any) -> None:
        tag = _tag(el)
        if tag in HEADINGS:
            self.heading(el, HEADINGS[tag])
        elif tag == "table":
            self.table(el)
        elif tag in ("ul", "ol", "menu"):
            self.list(el, ordered=tag == "ol")
        elif tag == "dl":
            self.definitions(el)
        elif tag == "pre":
            self.flush()
            for raw in el.text_content().splitlines():
                self.line(raw.rstrip())
        elif tag in ("br", "hr"):
            self.flush()
        elif tag == "img":
            alt = _one_line(el.get("alt") or "")
            if alt:
                self.inline.append(f" [image: {alt}] ")
        elif tag in BLOCKS or tag in ("li", "dt", "dd", "tr", "td", "th"):
            self.flush()
            self.children(el)
            self.flush()
        else:
            self.children(el)

    def children(self, el: Any) -> None:
        if el.text:
            self.inline.append(el.text)
        for child in el:
            self.walk(child)
            if child.tail:
                self.inline.append(child.tail)

    def heading(self, el: Any, level: int) -> None:
        self.flush()
        text = flat_text(el)
        if not text:
            return
        if level <= self.split_level:
            locator = locator_of(el)
            if self.sections[-1][1]:
                self.sections.append((locator, []))
            else:
                self.sections[-1] = (locator, self.sections[-1][1])
        self.prefix, saved = None, self.indent
        self.indent = ""
        self.line("#" * level + " " + text)
        self.indent = saved

    def list(self, el: Any, ordered: bool) -> None:
        self.flush()
        start = int(el.get("start")) if ordered and (el.get("start") or "").isdigit() else 1
        saved = self.indent
        n = start
        for child in el:
            if _tag(child) != "li":
                self.walk(child)
                continue
            self.flush()
            self.prefix = saved + (f"{n}. " if ordered else "- ")
            self.indent = saved + "  "
            self.children(child)
            self.flush()
            self.prefix = None
            self.indent = saved
            n += 1
            if child.tail:
                self.inline.append(child.tail)
        self.flush()

    def definitions(self, el: Any) -> None:
        self.flush()
        term: str | None = None
        for child in el.iter("dt", "dd"):
            if child.getparent() is not el and _tag(child.getparent()) != "div":
                continue
            text = flat_text(child)
            if _tag(child) == "dt":
                if term is not None:
                    self.line(term)
                term = text
            else:
                self.line(f"{term}: {text}" if term else text)
                term = None
        if term is not None:
            self.line(term)

    def table(self, el: Any) -> None:
        self.flush()
        if layout_table(el):
            self.children(el)
            self.flush()
            return
        caption = next((c for c in el if _tag(c) == "caption"), None)
        if caption is not None and flat_text(caption):
            self.line(flat_text(caption))
        rows = table_rows(el)
        if not rows:
            return
        width = max(len(r) for r in rows)
        rows = [r + [""] * (width - len(r)) for r in rows]
        lines = [table_line(r) for r in rows]
        lines.insert(1, table_line(["---"] * width))
        self.prefix, saved = None, self.indent
        self.indent = ""
        for text in lines:
            self.line(text)
        self.indent = saved

    def result(self) -> list[tuple[str | None, str]]:
        self.flush()
        return [(loc, "\n".join(lines)) for loc, lines in self.sections]


def table_line(cells: list[str]) -> str:
    return "| " + " | ".join(cells) + " |"


def _own_rows(table: Any) -> list[Any]:
    return table.xpath("./tr | ./thead/tr | ./tbody/tr | ./tfoot/tr")


def _own_cells(row: Any) -> list[Any]:
    return [c for c in row if _tag(c) in ("td", "th")]


def layout_table(table: Any) -> bool:
    if (table.get("role") or "").lower() in ("presentation", "none"):
        return True
    for row in _own_rows(table):
        for cell in _own_cells(row):
            for inner in cell.iterdescendants():
                if _tag(inner) in ("table", "ul", "ol", "dl", *HEADINGS):
                    return True
    return False


def _span(value: str | None, cap: int) -> int:
    return min(int(value), cap) if value and value.strip().isdigit() and int(value) > 0 else 1


def table_rows(table: Any) -> list[list[str]]:
    """Cells laid out on a grid. A spanned cell repeats its value in every slot it covers."""
    grid: list[list[str]] = []
    pending: dict[tuple[int, int], str] = {}
    rows = _own_rows(table)
    for r, row in enumerate(rows):
        out: list[str] = []
        col = 0
        cells = iter(_own_cells(row))
        while True:
            if (r, col) in pending:
                out.append(pending.pop((r, col)))
                col += 1
                continue
            cell = next(cells, None)
            if cell is None:
                break
            text = flat_text(cell).replace("|", "/")
            colspan = _span(cell.get("colspan"), MAX_COLSPAN)
            rowspan = min(_span(cell.get("rowspan"), MAX_ROWSPAN), len(rows) - r)
            for dc in range(colspan):
                out.append(text)
                for dr in range(1, rowspan):
                    pending[(r + dr, col + dc)] = text
            col += colspan
        # Spans that reach past the last cell of the row.
        while any(k[0] == r for k in pending):
            nxt = min(k[1] for k in pending if k[0] == r)
            out.extend([""] * (nxt - col))
            out.append(pending.pop((r, nxt)))
            col = nxt + 1
        if any(cell.strip() for cell in out):
            grid.append(out)
    return grid


_INLINE_BREAK = BLOCKS | {"br", "hr", "li", "dt", "dd", "tr", "td", "th", "table", "ul", "ol",
                          "dl", "pre", *HEADINGS}


def flat_text(el: Any) -> str:
    """The text of an element on one line. Block boundaries become spaces; inline ones don't."""
    parts: list[str] = []

    def visit(node: Any) -> None:
        tag = _tag(node)
        if tag == "img":
            alt = _one_line(node.get("alt") or "")
            if alt:
                parts.append(f" [image: {alt}] ")
        brk = tag in _INLINE_BREAK
        if brk:
            parts.append(" ")
        if node.text:
            parts.append(node.text)
        for child in node:
            visit(child)
            if child.tail:
                parts.append(child.tail)
        if brk:
            parts.append(" ")

    if el.text:
        parts.append(el.text)
    for child in el:
        visit(child)
        if child.tail:
            parts.append(child.tail)
    return _one_line("".join(parts))


# --- entry point ----------------------------------------------------------------------

def parse_html(text: str, main: str = "auto", hidden: str = "keep") -> HtmlDoc:
    import lxml.html

    text = _XML_DECL.sub("", text, count=1)
    if not text.strip():
        return HtmlDoc(sections=[(None, "")])
    parser = lxml.html.HTMLParser(remove_comments=True, remove_pis=True)
    root = lxml.html.document_fromstring(text, parser=parser)
    styled_elsewhere = _styled_elsewhere(root)
    structured = _clean(root)
    concealed = _conceal(root, hidden, styled_elsewhere)
    body = root.find("body")
    if body is None:
        body = root
    notes: list[str] = []
    if main != "off":
        whole = len(_norm(body.text_content()))
        block = main_block(body, text)
        _strip_chrome(block, page_level=block is body)
        kept = len(_norm(block.text_content()))
        if whole and kept / whole < LOW_MAIN_SHARE:
            notes.append(f"main content is {kept / whole:.0%} of the page text "
                         "(set QAECHI_HTML_MAIN=off to read the whole page)")
    else:
        block = body
    writer = _Writer()
    writer.walk(block)
    sections = writer.result()
    if len(sections) > 1 and not sections[0][1].strip():
        sections = sections[1:]
    return HtmlDoc(sections=sections, notes=notes, structured=structured, hidden=concealed)


def read_html_file(path: str) -> str:
    raw = Path(path).read_bytes()
    if path.lower().endswith(MHTML_EXTENSIONS):
        body, charset = read_mhtml(raw)
        return decode(body, charset)
    return decode(raw, _charset_of(_sidecar_content_type(path)))
