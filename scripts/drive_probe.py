"""Check by hand that Google Drive behaves the way the hosted site assumes.

The same test as "Test it" on the site's Drive page, for when there is no page to press it on:

    python scripts/drive_probe.py start     # makes test files and says what to do in Drive
    python scripts/drive_probe.py check     # looks at what you did
    python scripts/drive_probe.py clean     # puts the site's own test files in the bin

It uses the site's own settings (LIVE_DATA_DIR and the Google client) and the credentials that
were added on the page. It talks to the real Google Drive, only inside Rambass Live/Site check,
and it never deletes a file it did not make.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("phase", choices=("start", "check", "clean"))
    parser.add_argument("--data-dir", type=Path, help="default: LIVE_DATA_DIR")
    args = parser.parse_args(argv)

    from rambass.hosted.db.session import make_engine
    from rambass.hosted.drive.engine import DriveSync
    from rambass.hosted.drive.selftest import SelfTest
    from rambass.hosted.settings import Settings
    from rambass.hosted.store import Store

    settings = Settings(**({"data_dir": args.data_dir} if args.data_dir else {}))
    data = Path(settings.data_dir)
    database = data / "live.db"
    if not database.is_file():
        print(f"There is no site data in {data}.", file=sys.stderr)
        return 2
    engine = make_engine(database)
    sync = DriveSync(settings, engine, Store(data / "project", data / "blobs", engine))
    try:
        report = SelfTest(sync).run(args.phase)
    finally:
        engine.dispose()
    for step in report["steps"]:
        print(f"{'ok  ' if step['ok'] else 'FAIL'}  {step['title']}\n      {step['detail']}")
    for n, line in enumerate(report["todo"], 1):
        print(f"{n}. {line}")
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
