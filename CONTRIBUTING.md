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

## License

By contributing you agree that your work is released under the [Apache-2.0](LICENSE) license.
