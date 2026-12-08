"""運用 CLI。

  python -m app.cli init-db
  python -m app.cli ingest [--source BIS_EL ...] [--file path/to/list.csv]
  python -m app.cli screen-periodic
  python -m app.cli screen --name "Example Corp" [--alias ...] [--country CN]
  python -m app.cli seed-counterparties [--force]
"""

from __future__ import annotations

import argparse
import getpass
import json
import sys
from pathlib import Path

from app.config import get_settings
from app.db import init_db, session_scope
from app.ingestion.registry import build_registry, fetcher_for_file
from app.ingestion.service import run_ingestion
from app.logging_setup import setup_logging
from app.notify.notifier import build_notifier
from app.screening.matcher import QueryInfo
from app.screening.service import run_adhoc_screening, run_periodic_screening
from app.seed import seed_counterparties


def _actor() -> str:
    try:
        return f"cli:{getpass.getuser()}"
    except Exception:
        return "cli"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="app.cli")
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("init-db")
    p_ing = sub.add_parser("ingest")
    p_ing.add_argument("--source", action="append", help="list source code (repeatable). default: all")
    p_ing.add_argument("--file", type=Path, help="ingest a local CSV/JSON file for the single --source")
    sub.add_parser("screen-periodic")
    p_scr = sub.add_parser("screen")
    p_scr.add_argument("--name", required=True)
    p_scr.add_argument("--alias", action="append", default=[])
    p_scr.add_argument("--country")
    p_scr.add_argument("--min-score", type=float)
    p_seed = sub.add_parser("seed-counterparties")
    p_seed.add_argument("--force", action="store_true")
    args = parser.parse_args(argv)

    s = get_settings()
    setup_logging(s.log_level)
    init_db()
    notifier = build_notifier(s)

    if args.cmd == "init-db":
        print("ok")
        return 0
    if args.cmd == "ingest":
        registry = build_registry(s)
        if args.file:
            if not args.source or len(args.source) != 1:
                parser.error("--file requires exactly one --source")
            fetchers = [fetcher_for_file(args.source[0], args.file)]
        else:
            codes = args.source or sorted(registry)
            unknown = [c for c in codes if c not in registry]
            if unknown:
                parser.error(f"unknown source: {unknown}")
            fetchers = [registry[c] for c in codes]
        results = [run_ingestion(f, notifier, trigger="CLI", triggered_by=_actor()).__dict__ for f in fetchers]
        print(json.dumps(results, ensure_ascii=False, indent=2))
        return 0 if all(r["status"] == "SUCCESS" for r in results) else 1
    if args.cmd == "screen-periodic":
        r = run_periodic_screening(s, notifier, trigger="CLI", triggered_by=_actor())
        print(json.dumps(r.__dict__, ensure_ascii=False, indent=2))
        return 0 if r.status == "SUCCESS" else 1
    if args.cmd == "screen":
        q = QueryInfo(name=args.name, aliases=args.alias, country=args.country)
        with session_scope() as db:
            entry, outcome = run_adhoc_screening(
                db, s, q, executed_by=_actor(), min_score=args.min_score,
                query_payload={"name": args.name, "aliases": args.alias, "country": args.country,
                               "min_score": args.min_score},
            )
            print(json.dumps({"log_id": entry.id, "level": outcome.level, "top_score": outcome.top_score,
                              "matches": [m.to_dict() for m in outcome.matches]}, ensure_ascii=False, indent=2))
        return 0
    if args.cmd == "seed-counterparties":
        print(seed_counterparties(s, force=args.force))
        return 0
    return 2


if __name__ == "__main__":
    sys.exit(main())
