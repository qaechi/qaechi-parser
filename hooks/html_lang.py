# SPDX-FileCopyrightText: 2026 Taeyong Kang and qaechi-parser contributors
#
# SPDX-License-Identifier: Apache-2.0

"""MkDocs hook: the right <html lang> on the Korean docs.

The theme builds the docs with one language (theme.language: en), so Material writes
<html lang="en"> on every page, the Korean ones (docs/ko/) too. Search engines (Naver in
particular) and screen readers read that attribute as the page's language. This rewrites it from
the first part of the page URL, using extra.languages: /ko/... -> ko; everything else stays en.
Same hook as the organization site (qaechi.github.io, hooks/html_lang.py).
"""

import re

_HTML_LANG = re.compile(r'<html lang="[^"]*"')


def on_post_page(output, page, config):
    langs = {lang["code"]: lang["lang"] for lang in config["extra"].get("languages", [])}
    head = (page.url or "").split("/", 1)[0]
    lang = langs.get(head)
    if not lang or head == "en":
        return output
    return _HTML_LANG.sub(f'<html lang="{lang}"', output, count=1)
