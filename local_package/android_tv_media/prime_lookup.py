"""Command-line adapter for the shared exact-ID Prime catalog resolver."""

import base64
from dataclasses import asdict
import json
import logging
from pathlib import Path
import sqlite3
import sys

from prime import PrimeLookup


def main():
    try:
        content_id = json.loads(base64.b64decode(sys.argv[1], validate=True))
        if not isinstance(content_id, str):
            raise ValueError("Invalid Prime content ID")
        lookup = PrimeLookup(Path(__file__).parent / "prime.sqlite3")
        print(json.dumps({"status": "matched", **asdict(lookup.find(content_id))}))
    except (OSError, ValueError, sqlite3.Error) as err:
        logging.error("Prime-ID-Aufloesung fehlgeschlagen: %s", err)
        print(json.dumps({"status": "error", "error": str(err)}))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
