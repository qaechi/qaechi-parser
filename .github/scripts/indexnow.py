# SPDX-FileCopyrightText: 2026 Taeyong Kang and qaechi-parser contributors
#
# SPDX-License-Identifier: Apache-2.0

"""Tell IndexNow engines (Bing, Naver, Yandex, Seznam...) about the docs after a release deploy.

    python .github/scripts/indexnow.py --version 2.6 [--dry-run]

Run by .github/workflows/docs.yml after `mike deploy ... latest`. It waits until GitHub Pages
serves the new release (versions.json lists --version with the alias "latest"), reads the live
sitemap of /qaechi-parser/latest/ and POSTs every URL in it to https://api.indexnow.org/indexnow.
A release changes most pages, so all URLs are sent (about 20, far below the limit).

The key is the organization site's (qaechi.github.io, mkdocs.yml extra.indexnow_key): its key file
is served at https://qaechi.github.io/<key>.txt, which covers every path on the host, these docs
included. The key is public by design. Failures are printed, never fatal: a missed ping only means
the engines find the pages on their next crawl. Google does not use IndexNow (it reads the sitemap).
"""

from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET

HOST = "qaechi.github.io"
DOCS = f"https://{HOST}/qaechi-parser/"
KEY = "99d46821d11e631964e12828ae2ab158"
NS = {"s": "http://www.sitemaps.org/schemas/sitemap/0.9"}
UA = {"User-Agent": "qaechi-parser-docs-indexnow"}


def fetch(url: str) -> bytes:
    # A query string past the Pages CDN cache, so a just-deployed file is read, not a stale copy.
    req = urllib.request.Request(f"{url}?t={int(time.time())}", headers=UA)
    with urllib.request.urlopen(req, timeout=20) as r:
        return r.read()


def wait_for_release(version: str, timeout: int) -> bool:
    deadline = time.monotonic() + timeout
    while True:
        try:
            for v in json.loads(fetch(DOCS + "versions.json")):
                if v.get("version") == version and "latest" in v.get("aliases", []):
                    return True
        except (urllib.error.URLError, ValueError) as e:
            print(f"versions.json not readable yet ({e})")
        if time.monotonic() > deadline:
            return False
        time.sleep(15)


def main() -> int:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument(
        "--version", required=True, help="the mike version just deployed as latest, e.g. 2.6"
    )
    ap.add_argument(
        "--timeout", type=int, default=600, help="seconds to wait for GitHub Pages (default 600)"
    )
    ap.add_argument(
        "--dry-run", action="store_true", help="print the request instead of sending it"
    )
    args = ap.parse_args()

    if not wait_for_release(args.version, args.timeout):
        print(
            f"warning: {args.version} is not live as latest after {args.timeout}s; sending nothing"
        )
        return 0
    try:
        root = ET.fromstring(fetch(DOCS + "latest/sitemap.xml"))
    except (urllib.error.URLError, ET.ParseError) as e:
        print(f"warning: could not read the latest sitemap ({e}); sending nothing")
        return 0
    urls = [u.findtext("s:loc", "", NS).strip() for u in root.findall("s:url", NS)]
    urls = [u for u in urls if u.startswith(DOCS)]
    if not urls:
        print("nothing to send")
        return 0

    body = {"host": HOST, "key": KEY, "keyLocation": f"https://{HOST}/{KEY}.txt", "urlList": urls}
    if args.dry_run:
        print(json.dumps(body, indent=2))
        return 0
    req = urllib.request.Request(
        "https://api.indexnow.org/indexnow",
        data=json.dumps(body).encode(),
        headers={**UA, "Content-Type": "application/json; charset=utf-8"},
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            print(f"IndexNow: HTTP {r.status} for {len(urls)} URLs")
    except urllib.error.HTTPError as e:
        # 200/202 = accepted; 403 = key file not found; 422 = URLs not on this host; 429 = too many
        print(f"warning: IndexNow answered HTTP {e.code}: {e.read()[:200]!r}")
    except urllib.error.URLError as e:
        print(f"warning: IndexNow unreachable: {e}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
