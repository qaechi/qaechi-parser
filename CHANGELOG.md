# Changelog

All notable changes are listed here. Versions follow [Semantic Versioning](https://semver.org/)
and entries are generated from [Conventional Commits](https://www.conventionalcommits.org/).

## [2.16.7](https://github.com/qaechi/qaechi-parser/compare/qaechi-parser-v2.16.6...qaechi-parser-v2.16.7) (2027-01-01)


### Bug Fixes

* keep optional dependency licenses out of NOTICE ([#103](https://github.com/qaechi/qaechi-parser/issues/103)) ([cf75e51](https://github.com/qaechi/qaechi-parser/commit/cf75e51c5aa7899c68fc299437f9f2646029dd2a))

## [2.16.6](https://github.com/qaechi/qaechi-parser/compare/qaechi-parser-v2.16.5...qaechi-parser-v2.16.6) (2026-12-30)


### Bug Fixes

* give the evidence checks public names for qaechi-eval ([#101](https://github.com/qaechi/qaechi-parser/issues/101)) ([c470ccb](https://github.com/qaechi/qaechi-parser/commit/c470ccb1a36e15bf5cd11e59b11d2f7d71c19683))

## [2.16.5](https://github.com/qaechi/qaechi-parser/compare/qaechi-parser-v2.16.4...qaechi-parser-v2.16.5) (2026-12-27)


### Bug Fixes

* show the requested fields to Ollama models ([#99](https://github.com/qaechi/qaechi-parser/issues/99)) ([9b249fd](https://github.com/qaechi/qaechi-parser/commit/9b249fd4c36c3f1ca6c0f69c501153a7d51b2753))

## [2.16.4](https://github.com/qaechi/qaechi-parser/compare/qaechi-parser-v2.16.3...qaechi-parser-v2.16.4) (2026-12-21)


### Bug Fixes

* judge hidden text by what the page shows ([#96](https://github.com/qaechi/qaechi-parser/issues/96)) ([e017a1f](https://github.com/qaechi/qaechi-parser/commit/e017a1fdc27d394cbec4b0293c0dc74b2477d8e4))

## [2.16.3](https://github.com/qaechi/qaechi-parser/compare/qaechi-parser-v2.16.2...qaechi-parser-v2.16.3) (2026-12-19)


### Documentation

* keep the logo and Kkachi out of the Apache-2.0 license ([#94](https://github.com/qaechi/qaechi-parser/issues/94)) ([27bfb06](https://github.com/qaechi/qaechi-parser/commit/27bfb062a77b31373edb9129d9e662d910bca91d))

## [2.16.2](https://github.com/qaechi/qaechi-parser/compare/qaechi-parser-v2.16.1...qaechi-parser-v2.16.2) (2026-12-19)


### Documentation

* keep the logo and Kkachi out of the Apache-2.0 license ([#92](https://github.com/qaechi/qaechi-parser/issues/92)) ([05973ff](https://github.com/qaechi/qaechi-parser/commit/05973ff27594f141f01c75a7680c67a2b02a9902))

## [2.16.1](https://github.com/qaechi/qaechi-parser/compare/qaechi-parser-v2.16.0...qaechi-parser-v2.16.1) (2026-12-19)


### Documentation

* use the logo with Kkachi the magpie ([#90](https://github.com/qaechi/qaechi-parser/issues/90)) ([de6ceac](https://github.com/qaechi/qaechi-parser/commit/de6ceac9e1e16d54cc96fc3fece6cac0779325d2))

## [2.16.0](https://github.com/qaechi/qaechi-parser/compare/qaechi-parser-v2.15.0...qaechi-parser-v2.16.0) (2026-12-18)


### Features

* cover ID numbers in stored results, and report what the security checks found ([#88](https://github.com/qaechi/qaechi-parser/issues/88)) ([d0d519f](https://github.com/qaechi/qaechi-parser/commit/d0d519f4ce888f591577bdce67cfbe0c0b86dc68))

## [2.15.0](https://github.com/qaechi/qaechi-parser/compare/qaechi-parser-v2.14.0...qaechi-parser-v2.15.0) (2026-12-17)


### Features

* replace ID numbers before text goes to an external model, and put them back in the answer ([#86](https://github.com/qaechi/qaechi-parser/issues/86)) ([f771379](https://github.com/qaechi/qaechi-parser/commit/f7713799397046723729e7afebcd0840a71f2f49))

## [2.14.0](https://github.com/qaechi/qaechi-parser/compare/qaechi-parser-v2.13.0...qaechi-parser-v2.14.0) (2026-12-13)


### Features

* leave text no one can see out of what the model reads, and flag instruction-like text ([#84](https://github.com/qaechi/qaechi-parser/issues/84)) ([8588f0b](https://github.com/qaechi/qaechi-parser/commit/8588f0ba8d4b744990af88affe8fb04bbc28ed2c))

## [2.13.0](https://github.com/qaechi/qaechi-parser/compare/qaechi-parser-v2.12.1...qaechi-parser-v2.13.0) (2026-12-13)


### Features

* add anthropic and azure providers and a separate grade model ([#82](https://github.com/qaechi/qaechi-parser/issues/82)) ([f0bc4bb](https://github.com/qaechi/qaechi-parser/commit/f0bc4bb4562ccaab69331c69660319a37c5ca1f0))

## [2.12.1](https://github.com/qaechi/qaechi-parser/compare/qaechi-parser-v2.12.0...qaechi-parser-v2.12.1) (2026-12-13)


### Bug Fixes

* **ollama:** require every key so small models write quotes; check each value against its quote ([#80](https://github.com/qaechi/qaechi-parser/issues/80)) ([f5928ea](https://github.com/qaechi/qaechi-parser/commit/f5928ead21d33740991a8761e7b9cb854f4d8e7a))

## [2.12.0](https://github.com/qaechi/qaechi-parser/compare/qaechi-parser-v2.11.3...qaechi-parser-v2.12.0) (2026-12-12)


### Features

* add a doctor command that checks the model, key and server without a billed call ([#77](https://github.com/qaechi/qaechi-parser/issues/77)) ([ac9c392](https://github.com/qaechi/qaechi-parser/commit/ac9c392504b08fcf18ad69f0a7de4ed1c18c97ed))
* add an ollama provider that sizes the context to each document and never keeps a cut answer ([#75](https://github.com/qaechi/qaechi-parser/issues/75)) ([b804b31](https://github.com/qaechi/qaechi-parser/commit/b804b31a8438837cef0bc17257f900a8f8a335af))
* count model tokens and call time per provider, and send one call at a time to Ollama ([#79](https://github.com/qaechi/qaechi-parser/issues/79)) ([55645e9](https://github.com/qaechi/qaechi-parser/commit/55645e9e1251942ebe606c03f60d9fb12ea6c574))
* set embeddings apart from the chat model, with local Ollama embeddings and a dimension check ([#78](https://github.com/qaechi/qaechi-parser/issues/78)) ([1a45dd1](https://github.com/qaechi/qaechi-parser/commit/1a45dd10c7af3eea53fe42c91f8d2d6ec20af68a))

## [2.11.3](https://github.com/qaechi/qaechi-parser/compare/qaechi-parser-v2.11.2...qaechi-parser-v2.11.3) (2026-12-08)


### Documentation

* add Korean getting started and parsing rules pages ([#67](https://github.com/qaechi/qaechi-parser/issues/67)) ([19ef231](https://github.com/qaechi/qaechi-parser/commit/19ef2314b482d7564e6c8f9d8cd4960cecf68549))

## [2.11.2](https://github.com/qaechi/qaechi-parser/compare/qaechi-parser-v2.11.1...qaechi-parser-v2.11.2) (2026-12-08)


### Documentation

* correct the OCR image size in the Dockerfile comment ([#64](https://github.com/qaechi/qaechi-parser/issues/64)) ([775ab8d](https://github.com/qaechi/qaechi-parser/commit/775ab8d1fd17c4abf3f2c8e7d48d3d4f9518fc51))

## [2.11.1](https://github.com/qaechi/qaechi-parser/compare/qaechi-parser-v2.11.0...qaechi-parser-v2.11.1) (2026-12-08)


### Bug Fixes

* keep large letter strokes when removing table rules before OCR ([#62](https://github.com/qaechi/qaechi-parser/issues/62)) ([180d1db](https://github.com/qaechi/qaechi-parser/commit/180d1db36cda35a5f47284359a2b4258f9236f60))

## [2.11.0](https://github.com/qaechi/qaechi-parser/compare/qaechi-parser-v2.10.1...qaechi-parser-v2.11.0) (2026-12-08)


### Features

* read scanned PDF pages and image files with Tesseract OCR (QAECHI_OCR) ([#59](https://github.com/qaechi/qaechi-parser/issues/59)) ([f754ca9](https://github.com/qaechi/qaechi-parser/commit/f754ca909ba37f07c0be7c86bc896b19925c9d0b))

## [2.10.1](https://github.com/qaechi/qaechi-parser/compare/qaechi-parser-v2.10.0...qaechi-parser-v2.10.1) (2026-12-07)


### Bug Fixes

* **ci:** wait until PyPI serves the release three times in a row before building the image ([#57](https://github.com/qaechi/qaechi-parser/issues/57)) ([74a11bb](https://github.com/qaechi/qaechi-parser/commit/74a11bb2f654c1aba7910fd2b752683b5378cb14))

## [2.10.0](https://github.com/qaechi/qaechi-parser/compare/qaechi-parser-v2.9.0...qaechi-parser-v2.10.0) (2026-12-07)


### Features

* read HWPX files with outline headings, merged table cells and page breaks ([#55](https://github.com/qaechi/qaechi-parser/issues/55)) ([ea2b9b1](https://github.com/qaechi/qaechi-parser/commit/ea2b9b1d21651c73afcfbfc5fe261c13fc1cc9d5))

## [2.9.0](https://github.com/qaechi/qaechi-parser/compare/qaechi-parser-v2.8.0...qaechi-parser-v2.9.0) (2026-12-07)


### Features

* return provenance.locator and sourceUrl, and read DOCX files ([#53](https://github.com/qaechi/qaechi-parser/issues/53)) ([1eb8285](https://github.com/qaechi/qaechi-parser/commit/1eb828569681335a76bd212a12a9804acf3a482e))

## [2.8.0](https://github.com/qaechi/qaechi-parser/compare/qaechi-parser-v2.7.1...qaechi-parser-v2.8.0) (2026-12-07)


### Features

* read HTML, XHTML and MHTML files with heading sections and locators ([#51](https://github.com/qaechi/qaechi-parser/issues/51)) ([9aba05b](https://github.com/qaechi/qaechi-parser/commit/9aba05be67ffda59faa3d91eca3177be96640af3))

## [2.7.1](https://github.com/qaechi/qaechi-parser/compare/qaechi-parser-v2.7.0...qaechi-parser-v2.7.1) (2026-12-05)


### Documentation

* drop the per-route analysis from the observability guide ([#49](https://github.com/qaechi/qaechi-parser/issues/49)) ([9589d58](https://github.com/qaechi/qaechi-parser/commit/9589d58261dbf1cd592c812f2135208bea18de17))

## [2.7.0](https://github.com/qaechi/qaechi-parser/compare/qaechi-parser-v2.6.2...qaechi-parser-v2.7.0) (2026-12-05)


### Features

* add JSON logs with job and trace IDs and a health port for the worker ([#47](https://github.com/qaechi/qaechi-parser/issues/47)) ([a1fc6dc](https://github.com/qaechi/qaechi-parser/commit/a1fc6dc091c48bc6122abdfc05f4e33244452723))

## [2.6.2](https://github.com/qaechi/qaechi-parser/compare/qaechi-parser-v2.6.1...qaechi-parser-v2.6.2) (2026-12-05)


### Documentation

* restructure the API reference page ([#43](https://github.com/qaechi/qaechi-parser/issues/43)) ([515876c](https://github.com/qaechi/qaechi-parser/commit/515876cb219e1f74dc7cbacc83d979907d58398c))

## [2.6.1](https://github.com/qaechi/qaechi-parser/compare/qaechi-parser-v2.6.0...qaechi-parser-v2.6.1) (2026-12-04)


### Documentation

* search engine improvements (html lang, hreflang, IndexNow, project URLs) ([#41](https://github.com/qaechi/qaechi-parser/issues/41)) ([df5c03e](https://github.com/qaechi/qaechi-parser/commit/df5c03ea2c074dea7a51f04f8957b5d1d38ae022))

## [2.6.0](https://github.com/qaechi/qaechi-parser/compare/qaechi-parser-v2.5.0...qaechi-parser-v2.6.0) (2026-12-03)


### Features

* return runId and errorCode in result events ([#39](https://github.com/qaechi/qaechi-parser/issues/39)) ([da201b6](https://github.com/qaechi/qaechi-parser/commit/da201b6478b30247d377a2f2d0273647b5480d53))

## [2.5.0](https://github.com/qaechi/qaechi-parser/compare/qaechi-parser-v2.4.3...qaechi-parser-v2.5.0) (2026-12-03)


### Features

* read sources from S3 and S3-compatible stores ([#36](https://github.com/qaechi/qaechi-parser/issues/36)) ([1b2d4dc](https://github.com/qaechi/qaechi-parser/commit/1b2d4dc79d8282d7ff93e139d53098c16416d964))

## [2.4.3](https://github.com/qaechi/qaechi-parser/compare/qaechi-parser-v2.4.2...qaechi-parser-v2.4.3) (2026-12-01)


### Bug Fixes

* **docs:** give the version redirect page a description and h1, drop meta refresh, shorten long titles ([#33](https://github.com/qaechi/qaechi-parser/issues/33)) ([1e19c0f](https://github.com/qaechi/qaechi-parser/commit/1e19c0f3faba49e8ec8df55c7dda6d194f847b87))

## [2.4.2](https://github.com/qaechi/qaechi-parser/compare/qaechi-parser-v2.4.1...qaechi-parser-v2.4.2) (2026-12-01)


### Bug Fixes

* move AGPL PyMuPDF to an opt-in extra and add DCO, SPDX/REUSE ([#30](https://github.com/qaechi/qaechi-parser/issues/30)) ([1bcaee6](https://github.com/qaechi/qaechi-parser/commit/1bcaee60f4a4b10ddb041f1295cd5bd946fb33db))

## [2.4.1](https://github.com/qaechi/qaechi-parser/compare/qaechi-parser-v2.4.0...qaechi-parser-v2.4.1) (2026-12-01)


### Documentation

* add search structured data, favicons and a descriptive home title ([#28](https://github.com/qaechi/qaechi-parser/issues/28)) ([57b9026](https://github.com/qaechi/qaechi-parser/commit/57b902666d46246297ad3b3f58d2a3cbef1d76b9))

## [2.4.0](https://github.com/qaechi/qaechi-parser/compare/qaechi-parser-v2.3.4...qaechi-parser-v2.4.0) (2026-12-01)


### Features

* result cache and shared LLM rate limit with Redis ([#26](https://github.com/qaechi/qaechi-parser/issues/26)) ([d68c78d](https://github.com/qaechi/qaechi-parser/commit/d68c78d9a11aa410f39f3a0c46e9b175d5c6b0e6))

## [2.3.4](https://github.com/qaechi/qaechi-parser/compare/qaechi-parser-v2.3.3...qaechi-parser-v2.3.4) (2026-11-30)


### Documentation

* point the quickstart at the bundled sample ledger ([#24](https://github.com/qaechi/qaechi-parser/issues/24)) ([8a4710b](https://github.com/qaechi/qaechi-parser/commit/8a4710b10f79660bad6a04353681ced90fb66fec))

## [2.3.3](https://github.com/qaechi/qaechi-parser/compare/qaechi-parser-v2.3.2...qaechi-parser-v2.3.3) (2026-11-30)


### Documentation

* add PyPI link to the hero, footer and Korean home ([#21](https://github.com/qaechi/qaechi-parser/issues/21)) ([3f36ddf](https://github.com/qaechi/qaechi-parser/commit/3f36ddf4aaf695aa0efb171b6a95f808beff9664))
* describe extraction neutrally and drop module status badges ([#23](https://github.com/qaechi/qaechi-parser/issues/23)) ([078b985](https://github.com/qaechi/qaechi-parser/commit/078b985b3ebc2aa65f42ea5dda293efbfcfb5f75))

## [2.3.2](https://github.com/qaechi/qaechi-parser/compare/qaechi-parser-v2.3.1...qaechi-parser-v2.3.2) (2026-11-30)


### Documentation

* home cards without top accent lines ([#18](https://github.com/qaechi/qaechi-parser/issues/18)) ([e19f2cd](https://github.com/qaechi/qaechi-parser/commit/e19f2cd1d87c75abee6018535c3cb4ee33e7959b))
* same header and hero layout as the org site ([#19](https://github.com/qaechi/qaechi-parser/issues/19)) ([3fb44e7](https://github.com/qaechi/qaechi-parser/commit/3fb44e76b008ffbbf7670edc192d4c18622b6bd1))

## [2.3.1](https://github.com/qaechi/qaechi-parser/compare/qaechi-parser-v2.3.0...qaechi-parser-v2.3.1) (2026-11-30)


### Documentation

* install from PyPI instead of the v1.2.7 git tag ([#16](https://github.com/qaechi/qaechi-parser/issues/16)) ([6d335e9](https://github.com/qaechi/qaechi-parser/commit/6d335e9c60405854928b337337b5a072836feeb4))

## [2.3.0](https://github.com/qaechi/qaechi-parser/compare/qaechi-parser-v2.2.0...qaechi-parser-v2.3.0) (2026-11-30)


### Features

* MySQL and MongoDB job stores ([#13](https://github.com/qaechi/qaechi-parser/issues/13)) ([ab7ab93](https://github.com/qaechi/qaechi-parser/commit/ab7ab93c6c09058d771b9c78ac6aef2870bcd77e))

## [2.2.0](https://github.com/qaechi/qaechi-parser/compare/qaechi-parser-v2.1.0...qaechi-parser-v2.2.0) (2026-11-30)


### Features

* Kafka queue mode with worker pool and PostgreSQL store ([#11](https://github.com/qaechi/qaechi-parser/issues/11)) ([b595442](https://github.com/qaechi/qaechi-parser/commit/b5954427abc874f3e6b0a8e4a2c64e368d4d53f8))

## [2.1.0](https://github.com/qaechi/qaechi-parser/compare/qaechi-parser-v2.0.0...qaechi-parser-v2.1.0) (2026-11-30)


### Features

* OpenTelemetry metrics and traces ([#9](https://github.com/qaechi/qaechi-parser/issues/9)) ([35593e4](https://github.com/qaechi/qaechi-parser/commit/35593e43450888bbf3eff01e025816b20ed21348))

## [2.0.0](https://github.com/qaechi/qaechi-parser/compare/qaechi-parser-v1.2.8...qaechi-parser-v2.0.0) (2026-11-29)


### ⚠ BREAKING CHANGES

* make the HTTP service an optional extra and prepare PyPI release ([#6](https://github.com/qaechi/qaechi-parser/issues/6))

### Features

* make the HTTP service an optional extra and prepare PyPI release ([#6](https://github.com/qaechi/qaechi-parser/issues/6)) ([c24f335](https://github.com/qaechi/qaechi-parser/commit/c24f3354c0418e44e770f11c75bbbb107955f8d2))

## [1.2.8](https://github.com/qaechi/qaechi-parser/compare/qaechi-parser-v1.2.7...qaechi-parser-v1.2.8) (2026-11-29)


### Documentation

* maintainer section, richer app guide and home page ([#5](https://github.com/qaechi/qaechi-parser/issues/5)) ([ae43a45](https://github.com/qaechi/qaechi-parser/commit/ae43a45e9a35145cc151ee3f1e6a7344633ee077))
* show the XLSX text saving on the benchmark chart ([#3](https://github.com/qaechi/qaechi-parser/issues/3)) ([7246e6d](https://github.com/qaechi/qaechi-parser/commit/7246e6dc458d91c5670ffeae421d9d20b1382af2))

## 1.2.7 (2026-11-29)


### Documentation

* add Korean model guide and remove the edit button

## 1.2.6 (2026-11-29)


### Documentation

* model guide, detailed pipeline diagrams, light theme by default

## 1.2.5 (2026-11-29)


### Bug Fixes

* add google_site_verification 3

## 1.2.4 (2026-11-29)


### Bug Fixes

* add google_site_verification 2

## 1.2.3 (2026-11-29)


### Bug Fixes

* add google_site_verification

## 1.2.2 (2026-11-29)


### Bug Fixes

* connect to website

## 1.2.1 (2026-11-29)


### Documentation

* add MkDocs Material site and move to qaechi

## 1.2.0 (2026-11-29)


### Features

* document parsing rules, improve PPTX/XLSX/PDF loading, add benchmark

## 1.1.0 (2026-11-29)


### Features

* initial public release of qaechi-parser

## 1.0.0 (2026-11-29)

First public release.

### Features

* Evidence-first extraction: every value carries `quote`, `page` and `chunkId`
* Verbatim quote check against the source text (`quoteCheck.notInSource`)
* Parser plugin registry with `QAECHI_PLUGINS` and the `qaechi.parser.parsers` entry point group
* Built-in `ledger` parser for CSV and XLSX (every sheet)
* LLM route with field specs, groundedness grade, optional retrieve and rewrite
* LangGraph pipeline with a sequential fallback runner
* HTTP API (`/jobs`, `/results`, `/parsers`, `/health`) and `qaechi-parser` CLI
* Stub mode that starts with no keys and never invents values
