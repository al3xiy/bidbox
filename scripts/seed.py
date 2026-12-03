#!/usr/bin/env python3
"""Seed the synthetic tender, suppliers and regulations into the Agent API database."""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "agent_api"))

from app.config import Settings  # noqa: E402
from app.services import build_context  # noqa: E402
from app.seed import seed_synthetic  # noqa: E402


async def run(args: argparse.Namespace) -> None:
    settings = Settings(data_dir=ROOT / "data")
    if args.db:
        settings.db_path = Path(args.db)
    context = build_context(settings)
    try:
        result = await seed_synthetic(
            context,
            include_adversarial=args.include_adversarial,
            regulations=not args.no_regulations,
        )
        print(json.dumps(result, indent=2))
    finally:
        await context.aclose()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--include-adversarial", action="store_true")
    parser.add_argument("--no-regulations", action="store_true")
    parser.add_argument("--db", help="Override the SQLite database path")
    asyncio.run(run(parser.parse_args()))


if __name__ == "__main__":
    main()
