# SPDX-FileCopyrightText: 2026 Taeyong Kang and qaechi-parser contributors
#
# SPDX-License-Identifier: Apache-2.0

"""Example plugin: read `Key: value` lines from a text file.

Run it:
    QAECHI_PLUGINS=examples.key_value_parser qaechi-parser parse examples/receipt.txt --doc-type receipt
"""

from qaechi.parser.registry import ParseInput, ParseOutput, register
from qaechi.parser.schemas import FieldValue, Provenance


@register("key_value", doc_types={"receipt"}, extensions=(".txt",), version="1")
def parse(doc: ParseInput) -> ParseOutput:
    out = ParseOutput()
    with open(doc.path, encoding="utf-8") as fh:
        for line in fh:
            key, sep, value = line.partition(":")
            if not sep or not key.strip():
                continue
            name = key.strip().lower().replace(" ", "_")
            out.fields[name] = FieldValue(
                value=value.strip(),
                confidence=1.0,
                provenance=Provenance(document_id=doc.document_id, page=1, quote=line.strip()),
            )
    return out
