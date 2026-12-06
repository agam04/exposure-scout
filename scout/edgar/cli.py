"""python -m scout.edgar.cli search "TSMC" --forms 10-K [--start 2025-01-01 --end 2025-12-31]
python -m scout.edgar.cli fetch <doc_url> [--form 10-K] [--cache]
python -m scout.edgar.cli resolve "Corning"
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from datetime import date, timedelta

from scout.edgar.client import SecClient, SecError
from scout.edgar.companies import company_index
from scout.edgar.fetch import NoCache, PostgresCache, fetch_sections
from scout.edgar.search import search_edgar
from scout.logging import setup_logging


async def run(args: argparse.Namespace) -> int:
    client = SecClient()
    try:
        if args.cmd == "search":
            end = date.fromisoformat(args.end) if args.end else date.today()
            start = date.fromisoformat(args.start) if args.start else end - timedelta(days=365)
            res = await search_edgar(client, args.query, args.forms.split(","), start, end)
            print(f"total={res.total} returned={len(res.hits)}")
            for h in res.hits[: args.limit]:
                print(f"{h.filing_date}  {h.form:6s} {h.company[:40]:40s} {h.accession}  {h.doc_url}")
        elif args.cmd == "fetch":
            doc = await fetch_sections(
                client, args.url, form=args.form, cache=PostgresCache() if args.cache else NoCache()
            )
            print(f"accession={doc.accession} chars={doc.n_chars} cached={doc.cached}")
            for s in doc.sections:
                print(f"  section {s.name:14s} [{s.start}:{s.end}] {s.end - s.start} chars")
            print(f"  passages={len(doc.passages)}")
            for p in doc.passages[: args.show]:
                print(f"  - {p.id} {p.section} [{p.start}:{p.end}] {p.text[:160]!r}")
        elif args.cmd == "resolve":
            idx = await company_index(client)
            c = idx.resolve(args.name)
            print(json.dumps(c.model_dump() if c else {"unresolved": args.name}))
            if not c:
                print("candidates:", [x.title for x in idx.candidates(args.name)])
        return 0
    except SecError as e:
        print(json.dumps({"error": e.as_dict()}), file=sys.stderr)
        return 2
    finally:
        await client.aclose()


def main() -> int:
    setup_logging("WARNING")
    ap = argparse.ArgumentParser(prog="scout.edgar.cli")
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("search")
    s.add_argument("query")
    s.add_argument("--forms", default="10-K")
    s.add_argument("--start")
    s.add_argument("--end")
    s.add_argument("--limit", type=int, default=10)
    f = sub.add_parser("fetch")
    f.add_argument("url")
    f.add_argument("--form", default="10-K")
    f.add_argument("--cache", action="store_true")
    f.add_argument("--show", type=int, default=3)
    r = sub.add_parser("resolve")
    r.add_argument("name")
    return asyncio.run(run(ap.parse_args()))


if __name__ == "__main__":
    sys.exit(main())
