# Contributing

Thanks for helping. Small, focused PRs get reviewed fastest.

## Where to start

- **Questions and ideas**: [Discussions](https://github.com/qaechi/qaechi-parser/discussions)
- **Bugs**: open an issue with the bug template
- **Good first issues**: look for the `good first issue` label
- **New parser**: open a "Parser request" issue first so we can agree on the layout rules

## Setup

```bash
git clone https://github.com/qaechi/qaechi-parser
cd qaechi-parser
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -e ".[dev]"
```

## Before you push

CI runs these in order. Run them locally first.

```bash
ruff check .
pytest
qaechi-parser serve & sleep 2 && curl -s http://127.0.0.1:3100/health
```

`ruff` is pinned in `pyproject.toml`. Import order (`I`) is the rule that fails most often;
`ruff check . --fix` sorts it.

## Rules of the codebase

- **Never fix values.** Return what the document says, even when totals do not add up.
- **Never invent values.** If nothing was read, return `null` and mark it `stub`.
- **Never lose data quietly.** If you skip or truncate, return the count.
- **No decisions here.** qaechi-parser proposes; the caller approves.
- **Heavy imports go inside functions** (pymupdf, openpyxl, langchain), so a minimal
  install still starts and answers `/health`.
- Comments explain *why*, not *what*. Keep them short.

## Commit messages

We use [Conventional Commits](https://www.conventionalcommits.org/). The release bot reads
them to pick the next version and write the changelog.

| Prefix | Release |
|---|---|
| `fix:` | patch (1.0.x) |
| `feat:` | minor (1.x.0) |
| `feat!:` or `BREAKING CHANGE:` in the body | major (x.0.0) |
| `docs:`, `test:`, `chore:`, `ci:`, `refactor:` | no release |

PR titles follow the same format, since PRs are squash-merged.

## Sign your commits (DCO)

Every commit in a PR must carry a `Signed-off-by` line. It certifies the
[Developer Certificate of Origin](https://developercertificate.org/): that you wrote the
change, or otherwise have the right to submit it under this project's license. A CI check
rejects PRs with unsigned commits.

```bash
git commit -s -m "fix: keep empty PDF pages"
# adds: Signed-off-by: Your Name <you@example.com>
```

Use your real name and an email you can be reached at. Forgot it? Sign the commits already
on the branch and force-push:

```bash
git rebase --signoff main
git push --force-with-lease
```

## License headers

New source files start with an SPDX header:

```python
# SPDX-FileCopyrightText: 2026 Taeyong Kang and qaechi-parser contributors
#
# SPDX-License-Identifier: Apache-2.0
```

`reuse annotate --copyright "Taeyong Kang and qaechi-parser contributors" --year 2026 --license Apache-2.0 <file>` writes it for you.

Other files are covered by [`REUSE.toml`](REUSE.toml). CI runs `reuse lint`; run it
yourself with `pipx run reuse lint`.

## License

Contributions are accepted under the [Apache-2.0](LICENSE) license (inbound = outbound),
certified per commit by the DCO sign-off above. There is no CLA.
