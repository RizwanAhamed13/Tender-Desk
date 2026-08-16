"""Build the local retrieval index from classified tender reference PDFs."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from services.tender_rag import DEFAULT_REFERENCE_DIR, REFERENCE_DB_PATH, build_reference_index


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("reference_dir", nargs="?", default=str(DEFAULT_REFERENCE_DIR))
    parser.add_argument("--db", default=str(REFERENCE_DB_PATH))
    parser.add_argument("--rebuild", action="store_true")
    args = parser.parse_args()
    result = build_reference_index(
        reference_dir=Path(args.reference_dir),
        db_path=Path(args.db),
        rebuild=args.rebuild,
    )
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
