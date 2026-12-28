"""Delete recordings in storage whose entry no longer exists.

Deleting an entry used to leave its recording in the bucket. This finds those
files; it only lists them unless --delete is given:

    docker compose exec api python -m app.scripts.delete_orphaned_recordings
    docker compose exec api python -m app.scripts.delete_orphaned_recordings --delete

Only keys VoiceVault writes are considered (uploads/<entry id>.<ext> and
files/<entry id>/<name>), and only files older than --min-age-hours, so uploads
and downloads in progress are left alone. Entries are looked up in the database
this API uses: do not run it with --delete on a bucket that a second VoiceVault
installation shares.
"""

import argparse
import re
from collections.abc import Iterator
from datetime import datetime, timedelta, timezone
from uuid import UUID

from sqlalchemy.orm import Session

from app.db.database import SessionLocal
from app.models.entry import Entry
from app.services.s3_service import S3Service

_UUID = r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}"
_KEY = re.compile(rf"(?:uploads/({_UUID})\.[^/]+|files/({_UUID})/[^/]+)")


def entry_id_of(key: str) -> UUID | None:
    """The entry a storage key belongs to; None for keys VoiceVault does not write."""

    match = _KEY.fullmatch(key)
    return UUID(match.group(1) or match.group(2)) if match else None


def orphans(
    db: Session,
    s3_service: S3Service,
    older_than: datetime,
) -> Iterator[tuple[str, int]]:
    """Key and size of every recording without an entry."""

    pages = s3_service.s3_client.get_paginator("list_objects_v2")
    for prefix in ("uploads/", "files/"):
        for page in pages.paginate(Bucket=s3_service.bucket_name, Prefix=prefix):
            found = [
                (item["Key"], item["Size"], entry_id_of(item["Key"]))
                for item in page.get("Contents", [])
                if item["LastModified"] < older_than
            ]
            ids = {entry_id for _, _, entry_id in found if entry_id is not None}
            existing = {
                row[0] for row in db.query(Entry.id).filter(Entry.id.in_(ids)).all()
            }
            for key, size, entry_id in found:
                if entry_id is not None and entry_id not in existing:
                    yield key, size


def clean_up(
    db: Session,
    s3_service: S3Service,
    *,
    delete: bool = False,
    min_age_hours: float = 24,
) -> dict[str, int]:
    older_than = datetime.now(timezone.utc) - timedelta(hours=min_age_hours)
    counters = {"orphaned": 0, "bytes": 0, "deleted": 0, "failed": 0}
    for key, size in orphans(db, s3_service, older_than):
        counters["orphaned"] += 1
        counters["bytes"] += size
        print(f"{size:>12}  {key}")
        if delete:
            counters["deleted" if s3_service.delete_file(key) else "failed"] += 1
    return counters


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--delete",
        action="store_true",
        help="delete the files; without it they are only listed",
    )
    parser.add_argument(
        "--min-age-hours",
        type=float,
        default=24,
        help="leave files younger than this alone (default: 24)",
    )
    args = parser.parse_args()

    db = SessionLocal()
    try:
        counters = clean_up(
            db,
            S3Service(),
            delete=args.delete,
            min_age_hours=args.min_age_hours,
        )
    finally:
        db.close()
    print(
        f"{counters['orphaned']} recordings without an entry "
        f"({counters['bytes'] / 1_000_000:.1f} MB)",
    )
    if args.delete:
        print(f"{counters['deleted']} deleted, {counters['failed']} failed")
    elif counters["orphaned"]:
        print("Nothing was deleted. Run again with --delete to delete them.")


if __name__ == "__main__":
    main()
