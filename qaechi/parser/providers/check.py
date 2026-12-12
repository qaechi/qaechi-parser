# SPDX-FileCopyrightText: 2026 Taeyong Kang and qaechi-parser contributors
#
# SPDX-License-Identifier: Apache-2.0

"""One line of `qaechi-parser doctor`."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

State = Literal["ok", "off", "warn", "fail"]


@dataclass(frozen=True)
class Check:
    name: str
    state: State
    summary: str
    hint: str = ""
