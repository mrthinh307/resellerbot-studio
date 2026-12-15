import argparse
import os
import sys
import unittest
from pathlib import Path

import db_helpers
from sqlalchemy.engine import make_url
from sqlalchemy.exc import ArgumentError


def main() -> None:
    parser = argparse.ArgumentParser(description="Run backend tests on temporary SQLite databases.")
    parser.add_argument("--postgres", action="store_true", help="Reset and use TEST_DATABASE_URL.")
    parser.add_argument("-p", "--pattern", default="test*.py", help="Test filename or glob.")
    args = parser.parse_args()

    if args.postgres:
        try:
            url = make_url(os.environ.get("TEST_DATABASE_URL", "").strip())
        except (ArgumentError, ValueError):
            parser.error("--postgres requires a valid TEST_DATABASE_URL in the process environment")
        if url.get_backend_name() not in {"postgres", "postgresql"} or not url.database:
            parser.error("TEST_DATABASE_URL must name a dedicated PostgreSQL test database")
        db_helpers.postgres_url = url

    unittest.main(
        module=None,
        argv=[sys.argv[0], "discover", "-s", str(Path(__file__).parent), "-p", args.pattern],
    )


if __name__ == "__main__":
    main()
