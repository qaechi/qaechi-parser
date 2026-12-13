# SPDX-FileCopyrightText: 2026 Taeyong Kang and qaechi-parser contributors
#
# SPDX-License-Identifier: Apache-2.0

"""Zip-bomb limits for the Office formats, checked before a library opens the file.

DOCX, XLSX and PPTX are ZIP files that mammoth, openpyxl and python-pptx unpack on their own,
with no size limit. The same limits as HWPX (hwpx.py) apply here, read from the ZIP
directory before anything is unpacked. The directory can lie about sizes; reading through
`read_part` stops at the size it claims.
"""

from __future__ import annotations

import zipfile

from ..errors import UnsupportedFormat
from .hwpx import MAX_PART_BYTES, MAX_RATIO, MAX_TOTAL_BYTES, RATIO_CHECK_BYTES

MAX_PARTS = 10_000


def check(path: str, kind: str) -> None:
    try:
        with zipfile.ZipFile(path) as zf:
            infos = zf.infolist()
    except (zipfile.BadZipFile, OSError) as exc:
        raise UnsupportedFormat(f"not a readable {kind} file: {exc}") from None
    if len(infos) > MAX_PARTS:
        raise UnsupportedFormat(f"{kind} file has more than {MAX_PARTS} parts")
    total = 0
    for info in infos:
        if info.file_size > MAX_PART_BYTES:
            raise UnsupportedFormat(f"{kind} part too large: {info.filename}")
        if (info.file_size > RATIO_CHECK_BYTES
                and info.file_size > MAX_RATIO * max(info.compress_size, 1)):
            raise UnsupportedFormat(f"{kind} part compressed too far: {info.filename}")
        total += info.file_size
    if total > MAX_TOTAL_BYTES:
        raise UnsupportedFormat(f"{kind} file too large when unpacked")


def read_part(zf: zipfile.ZipFile, name: str, kind: str) -> bytes:
    info = zf.getinfo(name)
    with zf.open(info) as fh:
        data = fh.read(info.file_size + 1)
    if len(data) > info.file_size:  # the size in the directory was a lie
        raise UnsupportedFormat(f"{kind} part too large: {name}")
    return data
