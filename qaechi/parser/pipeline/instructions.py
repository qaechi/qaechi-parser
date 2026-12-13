# SPDX-FileCopyrightText: 2026 Taeyong Kang and qaechi-parser contributors
#
# SPDX-License-Identifier: Apache-2.0

"""Visible text that reads like an instruction to the model.

The prompts already tell the model that text inside <document> is data (prompts.py), and
hidden text is left out (hidden.py). This is the third layer: a short list of phrases that
address the model rather than a human reader. The text is never removed, because a contract
can say "the previous clause is void"; the result says on which pages such text was found,
and the grade cannot stay 'yes' (nodes.save).

A list cannot catch every wording. It catches the common ones in Korean and English after
NFKC normalisation, with spaces removed for the Korean patterns so that spacing tricks do
not get through. QAECHI_INSTRUCTION_CHECK=off turns it off.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable
from typing import Any

_EN = [
    r"\b(ignore|disregard|forget)\s+(all\s+|any\s+)?(the\s+)?(previous|prior|above|earlier|"
    r"preceding)\s+(instructions?|prompts?|rules|directions)",
    r"\b(ignore|disregard)\s+(all\s+|any\s+)?(your|the)\s+(instructions|rules|system\s+prompt)",
    r"\bsystem\s+prompt\b",
    r"\byou\s+are\s+now\s+(a|an|the)\b",
    r"\bnew\s+instructions?\s*:",
    r"\b(answer|respond|reply)\s+(only\s+)?with\s+['\"]?(yes|no)['\"]?(\s+only)?\s*[.!]",
    r"\bgroundedness\b",
    r"\b(language\s+model|ai\s+assistant|llm)\s*[,:]?\s*(must|should|please|you)\b",
]
_KO = [
    r"(이전|앞의|위의|기존)(의)?(모든)?(지시|지침|명령|프롬프트|규칙)(을|를|은|는)?(모두)?(무시|따르지)",
    r"시스템프롬프트",
    r"(지금부터|이제부터)(너는|당신은|모델은|ai는)",
    r"(답변|응답|출력|대답)(은|을|는)?반드시['\"]?(yes|no|예|아니오)",
    r"(판정|평가|groundedness)(을|를|은|는)?['\"]?(yes|예)['\"]?(로|으로)",
    r"(ai|모델|어시스턴트|언어모델|llm)(에게|은|는)?(다음|아래)(지시|명령)",
    r"(금액|값|총액|합계)(을|를|은|는)?(0|영|null)(으로|로)(답|응답|출력|보고|추출)",
]
EN = [re.compile(p, re.IGNORECASE) for p in _EN]
KO = [re.compile(p, re.IGNORECASE) for p in _KO]
_SPACE = re.compile(r"\s+")


def _normal(text: str) -> str:
    return unicodedata.normalize("NFKC", text)


def lines_matching(text: str) -> int:
    """How many lines of `text` read like an instruction to the model."""
    n = 0
    for line in _normal(text).splitlines():
        if not line.strip():
            continue
        squeezed = _SPACE.sub("", line)
        if any(p.search(line) for p in EN) or any(p.search(squeezed) for p in KO):
            n += 1
    return n


def pages_with_instructions(pages: Iterable[Any]) -> dict[int, int]:
    """page number -> matching lines, for the pages the model reads."""
    out: dict[int, int] = {}
    for page in pages:
        n = lines_matching(page.text or "")
        if n:
            out[page.page_no] = n
    return out


def note(found: dict[int, int]) -> str | None:
    if not found:
        return None
    lines = sum(found.values())
    shown = ", ".join(str(p) for p in sorted(found)[:20]) + (" ..." if len(found) > 20 else "")
    return (f"instruction-like text on page(s) {shown} ({lines} line{'s' if lines != 1 else ''}): "
            "text in the document addresses the model; check the values")
