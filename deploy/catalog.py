"""Backup and restore command executed inside the release image."""

import argparse
import hashlib
import json
import os
import shutil
import sqlite3
import sys
import tarfile
from contextlib import closing
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from zoneinfo import ZoneInfo

from core.app import Busy, exclusive

CATALOG = "catalog.sqlite"
MANIFEST = "BACKUP.json"
OPTIONAL = ("runs.jsonl", "mode")
TABLES = ("snapshots", "price_events", "auto_runs", "runs")


def checksum(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def inventory(path):
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
        version = db.execute("PRAGMA user_version").fetchone()[0]
        if version != 1 or db.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
            raise ValueError("Catalog integrity or schema check failed")
        return {
            "schema": version,
            "counts": {
                t: db.execute(f"SELECT count(*) FROM {t}").fetchone()[0] for t in TABLES
            },
            "last_run_id": (
                db.execute(
                    "SELECT run_id FROM runs ORDER BY started DESC LIMIT 1"
                ).fetchone()
                or (None,)
            )[0],
        }


def backup(root, stage, image_ref, image_id):
    with (
        closing(
            sqlite3.connect((root / CATALOG).as_uri() + "?mode=ro", uri=True)
        ) as src,
        closing(sqlite3.connect(stage / CATALOG)) as dst,
    ):
        src.backup(dst)
    names = [CATALOG]
    for name in OPTIONAL:
        if (root / name).is_file():
            shutil.copyfile(root / name, stage / name)
            names.append(name)
    manifest = {
        **inventory(stage / CATALOG),
        "thai_time": datetime.now(ZoneInfo("Asia/Bangkok")).isoformat(),
        "image_ref": image_ref,
        "image_id": image_id,
        "files": {name: checksum(stage / name) for name in names},
    }
    (stage / MANIFEST).write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    with tarfile.open(fileobj=sys.stdout.buffer, mode="w|") as archive:
        for name in (*names, MANIFEST):
            archive.add(stage / name, arcname=name, recursive=False)


def restore(root, stage):
    if any(p.name not in {"run.lock", stage.name} for p in root.iterdir()):
        raise ValueError("Restore requires a new, empty catalog volume")
    seen = set()
    with tarfile.open(fileobj=sys.stdin.buffer, mode="r|") as archive:
        for member in archive:
            if (
                member.name not in (CATALOG, MANIFEST, *OPTIONAL)
                or member.name in seen
                or not member.isfile()
            ):
                raise ValueError("Unexpected backup archive entry")
            with (
                archive.extractfile(member) as src,
                (stage / member.name).open("xb") as dst,
            ):
                shutil.copyfileobj(src, dst)
            seen.add(member.name)
    if not {CATALOG, MANIFEST} <= seen:
        raise ValueError("Backup catalog or manifest missing")
    manifest = json.loads((stage / MANIFEST).read_text("utf-8"))
    checksums = {name: checksum(stage / name) for name in seen - {MANIFEST}}
    if checksums != manifest["files"]:
        raise ValueError("Backup checksum mismatch")
    status = inventory(stage / CATALOG)
    if any(manifest[key] != value for key, value in status.items()):
        raise ValueError("Restored catalog differs from backup inventory")
    moved = []
    try:
        for name in (*OPTIONAL, CATALOG):
            if name in seen:
                (stage / name).rename(root / name)
                moved.append(name)
    except OSError:
        for name in moved:
            (root / name).unlink()
        raise
    print(json.dumps(status))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("operation", choices=["backup", "restore"])
    parser.add_argument("--image-ref", default="")
    parser.add_argument("--image-id", default="")
    args = parser.parse_args()
    root = Path(os.environ["VMS_DATA"]).resolve()
    try:
        with exclusive(root), TemporaryDirectory(dir=root) as temp:
            if args.operation == "backup":
                backup(root, Path(temp), args.image_ref, args.image_id)
            else:
                restore(root, Path(temp))
    except (
        Busy,
        OSError,
        ValueError,
        sqlite3.Error,
        tarfile.TarError,
        KeyError,
    ) as exc:
        parser.exit(
            1, f"Catalog {args.operation} failed ({type(exc).__name__}): {exc}\n"
        )


if __name__ == "__main__":
    main()
