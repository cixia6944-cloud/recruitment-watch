"""Compare two complete recruitment snapshots by recruitmentId."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any


def _iso_utc(value: datetime) -> str:
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _status(record: dict[str, Any]) -> str:
    return str(record.get("recruitmentStatus") or "")


def _index(records: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    indexed: dict[str, dict[str, Any]] = {}
    for record in records:
        recruitment_id = record["recruitmentId"]
        if recruitment_id in indexed:
            raise ValueError(f"duplicate recruitmentId: {recruitment_id}")
        indexed[recruitment_id] = record
    return indexed


def build_changes(
    previous: list[dict[str, Any]],
    current: list[dict[str, Any]],
    run_at: datetime,
) -> dict[str, Any]:
    previous_by_id = _index(previous)
    current_by_id = _index(current)

    added = [
        record
        for record in current
        if record["recruitmentId"] not in previous_by_id
    ]
    gone = [
        record
        for record in previous
        if record["recruitmentId"] not in current_by_id
    ]

    status_changed: list[dict[str, str]] = []
    for record in current:
        recruitment_id = record["recruitmentId"]
        old_record = previous_by_id.get(recruitment_id)
        if old_record is None:
            continue
        old_status = _status(old_record)
        new_status = _status(record)
        if old_status != new_status:
            status_changed += [
                {
                    "id": recruitment_id,
                    "name": str(record.get("recruitmentName") or ""),
                    "from": old_status,
                    "to": new_status,
                }
            ]

    return {
        "runAt": _iso_utc(run_at),
        "added": added,
        "gone": gone,
        "statusChanged": status_changed,
        "total": len(current),
    }
