#!/usr/bin/env python3
"""Build the single persistent Journey to the West test DB template."""

from __future__ import annotations

import argparse

from app.testing.demo_database import build_demo_test_db_template


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--force",
        action="store_true",
        help="Rebuild the template even when the existing template is valid.",
    )
    args = parser.parse_args()
    path = build_demo_test_db_template(force=args.force)
    print(path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
