# syntax=docker/dockerfile:1
# qaechi-parser image: the HTTP API (the default command) and, with `qaechi-parser worker`, the Kafka worker.
#
# Releases are built from the PyPI package of the same version and published as
# ghcr.io/qaechi/parser by .github/workflows/image.yml:
#   docker build --build-arg VERSION=1.2.3 -t qaechi-parser .
# Without VERSION this checkout is installed instead (CI and local development):
#   docker build -t qaechi-parser .
#   docker run -p 127.0.0.1:3100:3100 --env-file .env qaechi-parser
#
# The base image is pinned by digest and Dependabot proposes new ones. A released version is
# rebuilt on a newer base as the next revision (for example 1.2.3-r2), see image.yml.
FROM python:3.15.2-slim@sha256:08a4c22c92b79ec821a7ad49768480039ee5b7accac3955228e75366e30abc8e

LABEL org.opencontainers.image.source="https://github.com/qaechi/qaechi-parser" \
      org.opencontainers.image.licenses="Apache-2.0"

ARG VERSION=
# `all` is every extra except pymupdf, so the image has no AGPL code. Add ",pymupdf" in your
# own build to opt in to the AGPL-3.0 PDF engine (see the license note in the README).
ARG EXTRAS=all
# VARIANT=ocr adds Tesseract with Korean and English data and the `ocr` extra, and turns OCR on
# (QAECHI_OCR=tesseract; set it to off to keep the image and skip OCR). Published as the -ocr
# tags. The default image has no OCR: Tesseract, its libraries and the language data add about
# 90 MB (uncompressed) and more packages to scan.
ARG VARIANT=
# Debian security updates first: the base image can lag behind them by days.
# Installers are removed at the end: the service never installs anything at runtime, and pip
# vendors an old copy of setuptools' pkg_resources that scanners report.
# The checkout is mounted only for this step (read-write, changes are thrown away), so source
# builds leave nothing of it in the image.
RUN --mount=type=bind,target=/src,rw \
    case "$VARIANT" in "") extras="$EXTRAS" ;; ocr) extras="$EXTRAS,ocr" ;; \
      *) echo "unknown VARIANT=$VARIANT (use ocr or leave it empty)"; exit 1 ;; esac \
 && apt-get update && apt-get upgrade -y --no-install-recommends \
 && if [ "$VARIANT" = ocr ]; then apt-get install -y --no-install-recommends \
      tesseract-ocr tesseract-ocr-kor tesseract-ocr-eng; fi \
 && rm -rf /var/lib/apt/lists/* \
 && pip install --no-cache-dir --upgrade pip \
 && if [ -n "$VERSION" ]; then spec="qaechi-parser[${extras}]==${VERSION}"; else spec="/src[${extras}]"; fi \
 && pip install --no-cache-dir "$spec" \
 && python -m pip uninstall -y setuptools wheel pip \
 && useradd --create-home --uid 10001 qaechi
USER qaechi
# Empty (OCR off) in the default image, tesseract in the ocr variant.
ENV QAECHI_OCR=${VARIANT:+tesseract}
WORKDIR /home/qaechi
EXPOSE 3100
# For the API. A worker container has no HTTP port: run it with --no-healthcheck, or set
# `healthcheck: disable: true` in compose.
HEALTHCHECK --interval=10s --timeout=3s --retries=12 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:3100/health')"
# 0.0.0.0 inside the container only. Publish the port on loopback or an internal network.
CMD ["qaechi-parser", "serve", "--host", "0.0.0.0", "--port", "3100"]
