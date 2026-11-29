# Security Policy

## Supported versions

| Version | Supported |
|---|---|
| 1.x | yes |

## Reporting a vulnerability

Please **do not open a public issue.** Use
[Report a vulnerability](https://github.com/qaechi/qaechi-parser/security/advisories/new)
(GitHub private advisory). Include steps to reproduce and the version.

You should get a reply within 7 days. Fixes ship as a patch release with an advisory.

## Deployment notes

- Bind to `127.0.0.1` (the default). The token is a second layer, not the main one.
- Keep `QAECHI_API_DOCS` off in production; the schema lists every route.
- Source documents may contain personal data. Temp copies are deleted after each job;
  do not log document text.
