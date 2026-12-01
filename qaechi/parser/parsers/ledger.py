# SPDX-FileCopyrightText: 2026 Taeyong Kang and qaechi-parser contributors
#
# SPDX-License-Identifier: Apache-2.0

"""Ledger parser: a table of labels and amounts (CSV, XLSX, XLSM).

doc_type `ledger`. In each sheet it looks for a header row with a label column and
an amount column, then reads every row below it as a line item. A row labelled
"total" becomes the total.

Values are read as written. If the lines do not add up to the total, both are
returned unchanged; a mismatch is a signal for the caller, not something to fix.
Rows that cannot be read are counted in `skippedRows`, never dropped silently.
"""

from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation

from ..pipeline.load import SheetRows, load_csv_rows, load_xlsx_sheets, row_text
from ..registry import LayoutError, ParseInput, ParseOutput, register
from ..schemas import FieldValue, LineItem, Provenance

LABEL_WORDS = re.compile(r"^(item|description|label|name|account|항목|내역|품목|적요|계정)", re.I)
AMOUNT_WORDS = re.compile(r"(amount|total|price|sum|value|금액|합계|청구액|지급액)", re.I)
TOTAL_LABEL = re.compile(r"^\s*(grand\s+)?(total|합계|총계|총액)\s*$", re.I)
HEADER_DEPTH = 20
_CURRENCY = re.compile(r"[,\s₩$€£¥원]")


def _cell(value: object) -> str:
    return "" if value is None else str(value).strip()


def find_header(rows: list[list[object]]) -> tuple[int, int, int] | None:
    """Return (row index, label column, amount column) or None."""
    for r, row in enumerate(rows[:HEADER_DEPTH]):
        cells = [_cell(c) for c in row]
        label = next((i for i, c in enumerate(cells) if LABEL_WORDS.search(c)), None)
        amount = next((i for i, c in enumerate(cells)
                       if i != label and AMOUNT_WORDS.search(c)), None)
        if label is not None and amount is not None:
            return r, label, amount
    return None


def to_number(value: object) -> int | float | None:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return int(value) if value.is_integer() else value
    text = _CURRENCY.sub("", str(value))
    negative = text.startswith("(") and text.endswith(")")
    text = text.strip("()")
    if not text:
        return None
    try:
        number = Decimal(text)
    except InvalidOperation:
        return None
    number = -number if negative else number
    return int(number) if number == number.to_integral_value() else float(number)


def _sheet(doc: ParseInput, sheet: SheetRows, out: ParseOutput) -> dict[str, object] | None:
    found = find_header(sheet.rows)
    if found is None:
        return None
    header, label_col, amount_col = found
    skipped = 0
    lines = 0
    for r in range(header + 1, len(sheet.rows)):
        row = sheet.rows[r]
        label = _cell(row[label_col]) if label_col < len(row) else ""
        raw = row[amount_col] if amount_col < len(row) else None
        if not label and _cell(raw) == "":
            continue
        amount = to_number(raw)
        if not label or amount is None:
            skipped += 1
            continue
        value = FieldValue(value=amount, confidence=1.0, provenance=Provenance(
            document_id=doc.document_id, page=sheet.index, quote=row_text(row)))
        if TOTAL_LABEL.match(label):
            if out.total is not None:
                out.notes.append(f"more than one total row; kept the first ({sheet.name})")
                continue
            out.total = value
        else:
            out.lines.append(LineItem(label=label, amount=value))
            lines += 1
    return {"name": sheet.name, "headerRow": header + 1, "lines": lines,
            "skippedRows": skipped, "truncated": sheet.truncated}


@register("ledger", doc_types={"ledger"}, extensions=(".csv", ".xlsx", ".xlsm"), version="1")
def parse_ledger(doc: ParseInput) -> ParseOutput:
    sheets = ([load_csv_rows(doc.path)] if doc.path.lower().endswith(".csv")
              else load_xlsx_sheets(doc.path))
    out = ParseOutput()
    read: list[dict[str, object]] = []
    skipped_sheets: list[str] = []
    for sheet in sheets:
        info = _sheet(doc, sheet, out)
        if info is None:
            skipped_sheets.append(sheet.name)
            continue
        read.append(info)
        if sheet.truncated:
            out.notes.append(f"sheet '{sheet.name}' was truncated")
    if not read:
        raise LayoutError("no sheet has a label column and an amount column")
    if skipped_sheets:
        out.notes.append(f"skipped {len(skipped_sheets)} sheet(s) without a ledger header")
    out.payload = {"sheets": read, "skippedSheets": skipped_sheets}
    return out
