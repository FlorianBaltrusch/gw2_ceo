"""Download the version histories from the Guild Wars 2 Wiki and write the
documents the Changes page reads (assets/history/*.json).

    .venv/bin/python fetch_history.py            # sweep the wiki (only changed pages), write
    .venv/bin/python fetch_history.py --offline  # re-parse the cached pages only

The first run downloads about 2,500 pages in batches of 50 (a few minutes);
later runs ask for the revision ids and fetch only what changed. The server
renews the histories by itself (history_worker.py); this renews the committed
copy a fresh checkout serves, then commit assets/history/ (and api-cache/items).
See gw2ceo/history.py.
"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from gw2ceo import history  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--offline", action="store_true", help="only re-parse the cached pages")
    args = parser.parse_args()
    counts = history.write(offline=args.offline)
    for name, count in counts.items():
        print(f"{name:14} {count:5} entries")
    total, failed = history.icons()
    print(f"icons: {total} ({len(failed)} not found{': ' + ', '.join(failed[:20]) if failed else ''})")


if __name__ == "__main__":
    main()
