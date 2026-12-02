from __future__ import annotations

import argparse
from pathlib import Path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="buddy", description="Project Buddy")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--file", type=Path, help="Analyze a document (pdf/docx/md/txt)")
    group.add_argument("--listen", action="store_true", help="Capture a live meeting")
    group.add_argument("--list-devices", action="store_true", help="List audio devices")
    parser.parse_args(argv)
    print("Not implemented yet. Run scripts/benchmark.py first.")
    return 1
