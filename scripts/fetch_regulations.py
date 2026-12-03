#!/usr/bin/env python3
"""Download the official Kenya procurement legislation used by the RAG corpus.

The Kenya Law site currently returns an AWS WAF challenge to non-browser clients, so
this script uses official Government mirrors of the same publications and records the
source URLs. Run it from the repository root with the Agent API virtualenv Python.
"""
from __future__ import annotations

import sys
from datetime import date
from pathlib import Path

import httpx
from pypdf import PdfReader

ROOT = Path(__file__).resolve().parents[1]
DEST = ROOT / "data" / "regulations"

SOURCES = [
    {
        "filename": "Public_Procurement_and_Asset_Disposal_Act_2015_Revised_2022.pdf",
        "url": (
            "http://procurement.gau.ac.ke/wp-content/uploads/2024/08/"
            "Public-Procurement-and-Asset-Disposal-Act-33-of-2015-REVISED-EDITION-2022-1.pdf"
        ),
        "description": "Public Procurement and Asset Disposal Act, No. 33 of 2015, Revised Edition 2022",
    },
    {
        "filename": "Public_Procurement_and_Asset_Disposal_Regulations_2020.pdf",
        "url": (
            "https://www.treasury.go.ke/sites/default/files/PPDA/"
            "Public-Procurement-and-Asset-Disposal-Regulations-2020.pdf"
        ),
        "description": "Public Procurement and Asset Disposal Regulations, Legal Notice 69 of 2020",
    },
]


def main() -> int:
    DEST.mkdir(parents=True, exist_ok=True)
    for source in SOURCES:
        destination = DEST / source["filename"]
        if destination.exists() and destination.stat().st_size > 0:
            print(f"present: {destination.name}")
            continue
        print(f"downloading: {source['url']}")
        try:
            with httpx.Client(follow_redirects=True, timeout=120) as client:
                response = client.get(source["url"], headers={"User-Agent": "bid-box/0.1"})
                response.raise_for_status()
        except Exception as exc:
            print(f"failed to download {source['filename']}: {exc}", file=sys.stderr)
            print(
                "Download it manually and place it in data/regulations, or ask the user "
                "to supply the official file. Do not substitute invented text.",
                file=sys.stderr,
            )
            return 1
        content = response.content
        if not content.startswith(b"%PDF"):
            print(f"downloaded content is not a PDF: {source['filename']}", file=sys.stderr)
            return 1
        destination.write_bytes(content)
        try:
            pages = len(PdfReader(str(destination)).pages)
        except Exception:
            pages = "unknown"
        print(f"saved: {destination.name} ({len(content)} bytes, {pages} pages)")
    readme = DEST / "README.md"
    readme.write_text(
        "# Regulation corpus sources\n\n"
        f"Retrieved on {date.today().isoformat()} from official Government mirrors.\n\n"
        + "\n".join(
            f"- **{source['description']}**\n  - source: {source['url']}\n"
            f"  - file: `{source['filename']}`\n"
            for source in SOURCES
        )
        + "\nThe legislative content itself is not copyrighted. Kenya Law publishes the "
        "revised legislation under a CC BY-NC-SA 4.0 licence. These PDFs are ignored by "
        "git; run `python scripts/fetch_regulations.py` after cloning.\n\n"
        "Note: the Regulations file is the Legal Notice 69 of 2020 as published by the "
        "National Treasury. The Kenya Law 31 December 2022 revision could not be fetched "
        "automatically because the site returned a WAF challenge. See docs/DEVIATIONS.md.\n",
        encoding="utf-8",
    )
    print(f"wrote: {readme}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
