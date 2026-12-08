# SPDX-FileCopyrightText: 2026 Taeyong Kang and qaechi-parser contributors
#
# SPDX-License-Identifier: Apache-2.0

"""Chunking. Tables are never split.

Splitting a table separates rows from their header and the numbers lose meaning.

  sheet pages  -> one chunk per page (the whole page is a table)
  other pages  -> cut into blocks: runs of table lines, and prose in between
                  table block -> kept whole, never cut
                  prose block -> recursive splitter (or a plain window without langchain)
                  small neighbouring blocks are packed together up to CHUNK_SIZE, so a
                  table keeps the sentence that introduces it when they fit

A line is a table line when it has at least TABLE_LINE_PIPES pipes (`| a | b |`,
`a | b | c`). Chunk text is kept verbatim so quotes can be checked against it.
"""

from __future__ import annotations

from dataclasses import dataclass

from .load import Page

CHUNK_SIZE = 1000
CHUNK_OVERLAP = 100
TABLE_LINE_PIPES = 2
# Kept for `looks_like_table`: a page with one wide row is treated as a table page.
_TABLE_PIPES = 4


@dataclass
class Chunk:
    ord: int
    page_no: int
    content: str
    # The page's position in the document (HTML section), copied to provenance.locator.
    locator: str | None = None
    # The page was read by OCR, copied to provenance.ocr.
    ocr: bool = False


def looks_like_table(text: str) -> bool:
    # When unsure, call it a table. Splitting a table loses more than keeping prose whole.
    return any(line.count("|") >= _TABLE_PIPES for line in text.splitlines())


def is_table_line(line: str) -> bool:
    return line.count("|") >= TABLE_LINE_PIPES


def blocks(text: str) -> list[tuple[bool, str]]:
    """Cut text into (is_table, block) runs. Joining the blocks with newlines gives the text."""
    out: list[tuple[bool, list[str]]] = []
    for line in text.splitlines():
        table = is_table_line(line)
        if out and out[-1][0] == table:
            out[-1][1].append(line)
        else:
            out.append((table, [line]))
    return [(table, "\n".join(lines)) for table, lines in out]


def context_header(doc_type: str, period: str | None, page_no: int, ocr: bool = False) -> str:
    parts = [f"doc: {doc_type}"]
    if period:
        parts.append(f"period: {period}")
    parts.append(f"p.{page_no}")
    if ocr:
        parts.append("ocr")  # tells the model this text was read from a scan
    return f"[{' | '.join(parts)}]\n"


def split_page(page: Page, size: int = CHUNK_SIZE) -> list[str]:
    text = page.text.strip()
    if not text:
        return []
    if page.kind == "sheet" or len(text) <= size:
        return [text]
    parts: list[str] = []
    buf = ""
    for table, block in blocks(text):
        block = block.strip("\n")
        if not block.strip():
            continue
        if buf and len(buf) + 1 + len(block) <= size:
            buf += "\n" + block
            continue
        if buf:
            parts.append(buf)
            buf = ""
        if table or len(block) <= size:
            buf = block
            continue
        pieces = split_prose(block, size)
        parts.extend(pieces[:-1])
        buf = pieces[-1]
    if buf:
        parts.append(buf)
    return parts


def chunk_pages(pages: list[Page], doc_type: str, period: str | None) -> list[Chunk]:
    out: list[Chunk] = []
    for page in pages:
        ocr = page.kind == "ocr"
        header = context_header(doc_type, period, page.page_no, ocr)
        for part in split_page(page):
            out.append(Chunk(ord=len(out), page_no=page.page_no, content=header + part,
                             locator=page.locator, ocr=ocr))
    return out


def split_prose(text: str, size: int = CHUNK_SIZE, overlap: int = CHUNK_OVERLAP) -> list[str]:
    try:
        from langchain_text_splitters import RecursiveCharacterTextSplitter
    except ImportError:
        step = max(size - overlap, 1)
        return [text[i:i + size] for i in range(0, len(text), step)] or [text]
    return RecursiveCharacterTextSplitter(
        chunk_size=size, chunk_overlap=overlap, length_function=len).split_text(text)
