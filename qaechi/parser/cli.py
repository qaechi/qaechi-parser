# SPDX-FileCopyrightText: 2026 Taeyong Kang and qaechi-parser contributors
#
# SPDX-License-Identifier: Apache-2.0

"""Command line.

  qaechi-parser serve                       run the HTTP service on 127.0.0.1:3100
  qaechi-parser worker [--processes N]      run Kafka workers (queue mode)
  qaechi-parser parse FILE --doc-type T     parse one file and print JSON
  qaechi-parser parsers                     list registered parsers
  qaechi-parser doctor                      check the model, sources, cache and rate limit
"""

from __future__ import annotations

import argparse
import json
import logging
import sys

from . import __version__


def _field(text: str) -> dict[str, str]:
    # name[:kind[:description]]
    name, _, rest = text.partition(":")
    kind, _, description = rest.partition(":")
    return {"name": name, "kind": kind or "text", "description": description}


def _masking_ready() -> bool:
    """Masking that cannot work stops the command instead of failing every job."""
    from .pipeline import masking, output_mask

    ready = True
    for name, check in (("QAECHI_MASK_FOR_MODEL is on", masking.setup_error),
                        ("QAECHI_MASK_OUTPUT is set", output_mask.setup_error)):
        problem = check()
        if problem:
            print(f"{name}, but {problem[0]}: {problem[1]}", file=sys.stderr)
            ready = False
    return ready


def _serve(args: argparse.Namespace) -> int:
    try:
        import fastapi  # noqa: F401
        import uvicorn
    except ImportError:
        print("The HTTP service needs the server extra: pip install 'qaechi-parser[server]'",
              file=sys.stderr)
        return 2
    if not _masking_ready():
        return 2

    from . import logs

    uvicorn.run("qaechi.parser.api:app", host=args.host, port=args.port, reload=args.reload,
                **logs.uvicorn_options())
    return 0


def _worker(args: argparse.Namespace) -> int:
    try:
        import confluent_kafka  # noqa: F401
    except ImportError:
        print("The worker needs the kafka extra: pip install 'qaechi-parser[kafka,postgres]'",
              file=sys.stderr)
        return 2
    from . import config, worker

    if not config.kafka_bootstrap_servers():
        print("Set QAECHI_KAFKA_BOOTSTRAP_SERVERS (for example kafka:9092).", file=sys.stderr)
        return 2
    if not _masking_ready():
        return 2
    return worker.run(args.processes or config.worker_processes())


def _parse(args: argparse.Namespace) -> int:
    from .pipeline import parse_file

    if not _masking_ready():
        return 2
    result = parse_file(args.file, args.doc_type, fields=[_field(f) for f in args.field],
                        lines=args.lines, period=args.period, source_kind=args.source_kind)
    print(json.dumps(result.model_dump(mode="json", by_alias=True), ensure_ascii=False, indent=2))
    return 0


def _parsers(_args: argparse.Namespace) -> int:
    from . import registry

    for spec in registry.parsers():
        print(f"{spec.name}\t{spec.version}\t{','.join(sorted(spec.doc_types))}\t"
              f"{','.join(spec.extensions)}")
    return 0


def _doctor(_args: argparse.Namespace) -> int:
    from . import doctor

    checks = doctor.run()
    print(doctor.render(checks))
    return doctor.exit_code(checks)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="qaechi-parser", description="Evidence-first extraction.")
    parser.add_argument("--version", action="version", version=f"qaechi-parser {__version__}")
    parser.add_argument("-v", "--verbose", action="store_true")
    sub = parser.add_subparsers(dest="command", required=True)

    serve = sub.add_parser("serve", help="run the HTTP service")
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=3100)
    serve.add_argument("--reload", action="store_true")
    serve.set_defaults(func=_serve)

    work = sub.add_parser("worker", help="run Kafka workers (queue mode)")
    work.add_argument("--processes", type=int, default=0,
                      help="consumer processes (default QAECHI_WORKER_PROCESSES or 1)")
    work.set_defaults(func=_worker)

    parse = sub.add_parser("parse", help="parse one local file")
    parse.add_argument("file")
    parse.add_argument("--doc-type", required=True)
    parse.add_argument("--field", action="append", default=[],
                       help="name[:kind[:description]], repeatable")
    parse.add_argument("--lines", action="store_true", help="also extract line items and total")
    parse.add_argument("--period")
    parse.add_argument("--source-kind")
    parse.set_defaults(func=_parse)

    sub.add_parser("parsers", help="list registered parsers").set_defaults(func=_parsers)
    sub.add_parser("doctor", help="check the setup; exit code 2 if something fails"
                   ).set_defaults(func=_doctor)

    args = parser.parse_args(argv)
    from . import logs

    # QAECHI_LOG_FORMAT=json|text and QAECHI_LOG_LEVEL (logs.py). The worker sets up its own
    # processes the same way.
    logs.setup(logging.INFO if args.verbose else logging.WARNING)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
