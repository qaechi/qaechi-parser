# SPDX-FileCopyrightText: 2026 Taeyong Kang and qaechi-parser contributors
#
# SPDX-License-Identifier: Apache-2.0

"""MkDocs hook: the list of built page URLs, for hreflang (docs/overrides/main.html).

Only some pages are translated (docs/ko/<page>.md mirrors docs/<page>.md), so a page may list
another language in hreflang only when that page exists. This puts every documentation page's URL
(index.md -> "", ko/models.md -> "ko/models/") in extra.page_urls; the template checks the
counterpart against it.
"""


def on_files(files, config):
    # The home page is "./" here but "" as page.url; use the page.url form.
    urls = ("" if f.url == "./" else f.url for f in files.documentation_pages())
    config["extra"]["page_urls"] = sorted(urls)
    return files
