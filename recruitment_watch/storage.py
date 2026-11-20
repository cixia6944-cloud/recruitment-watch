"""Snapshot storage, readable CSV export, and retention cleanup."""

from __future__ import annotations

import csv
import io
import json
import os
import re
import tempfile
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Iterable


SNAPSHOT_NAME_RE = re.compile(r"^\d{8}T\d{6}_\d{6}Z\.json$")
CSV_COLUMNS = [
    "recruitmentId",
    "projectDisplayId",
    "recruitmentName",
    "status",
    "itemType",
    "hourlyRateMin",
    "hourlyRateMax",
    "devices",
    "domains",
    "applicationCount",
]


class SnapshotError(RuntimeError):
    """Raised when an existing snapshot cannot be trusted."""


@dataclass(frozen=True)
class Snapshot:
    path: Path
    records: list[dict[str, Any]]


def _atomic_write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    handle = tempfile.NamedTemporaryFile(
        mode="wb",
        dir=path.parent,
        prefix=f".{path.name}.",
        suffix=".tmp",
        delete=False,
    )
    temp_path = Path(handle.name)
    try:
        with handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp_path, path)
    except Exception:
        try:
            temp_path.unlink()
        except FileNotFoundError:
            pass
        raise


def write_json(path: Path, payload: Any) -> None:
    serialized = (
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
    ).encode("utf-8")
    _atomic_write(path, serialized)


def write_text(path: Path, text: str, encoding: str = "utf-8") -> None:
    _atomic_write(path, text.encode(encoding))


def _snapshot_paths(snapshot_dir: Path) -> list[Path]:
    if not snapshot_dir.exists():
        return []
    return sorted(
        (
            path
            for path in snapshot_dir.iterdir()
            if path.is_file() and SNAPSHOT_NAME_RE.match(path.name)
        ),
        key=lambda path: path.name,
    )


def latest_snapshot(snapshot_dir: Path) -> Snapshot | None:
    paths = _snapshot_paths(snapshot_dir)
    if not paths:
        return None

    path = paths[-1]
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise SnapshotError(f"cannot read latest snapshot {path}: {exc}") from exc

    if not isinstance(payload, list):
        raise SnapshotError(f"latest snapshot {path} is not a results array")

    seen: set[str] = set()
    for index, record in enumerate(payload):
        if not isinstance(record, dict):
            raise SnapshotError(
                f"latest snapshot {path} record {index} is not an object"
            )
        recruitment_id = record.get("recruitmentId")
        if not isinstance(recruitment_id, str) or not recruitment_id:
            raise SnapshotError(
                f"latest snapshot {path} record {index} has no recruitmentId"
            )
        if recruitment_id in seen:
            raise SnapshotError(
                f"latest snapshot {path} contains duplicate recruitmentId "
                f"{recruitment_id}"
            )
        seen.add(recruitment_id)
    return Snapshot(path=path, records=payload)


def _join_values(value: Any) -> str:
    if not isinstance(value, list):
        return "" if value is None else str(value)
    return "; ".join(str(item) for item in value)


def render_csv(records: Iterable[dict[str, Any]]) -> str:
    buffer = io.StringIO(newline="")
    writer = csv.DictWriter(
        buffer,
        fieldnames=CSV_COLUMNS,
        extrasaction="ignore",
        lineterminator="\n",
    )
    writer.writeheader()
    for record in records:
        writer.writerow(
            {
                "recruitmentId": record.get("recruitmentId", ""),
                "projectDisplayId": record.get("projectDisplayId", ""),
                "recruitmentName": record.get("recruitmentName", ""),
                "status": record.get("recruitmentStatus", ""),
                "itemType": record.get("itemType", ""),
                "hourlyRateMin": record.get("hourlyRateMin", ""),
                "hourlyRateMax": record.get("hourlyRateMax", ""),
                "devices": _join_values(record.get("workDevices")),
                "domains": _join_values(record.get("domains")),
                "applicationCount": record.get("applicationCount", ""),
            }
        )
    return buffer.getvalue()


def write_snapshot(
    output_dir: Path,
    records: list[dict[str, Any]],
    run_at: datetime,
    retention: int,
) -> Path:
    if retention < 1:
        raise ValueError("snapshot retention must be at least 1")

    snapshot_dir = output_dir / "snapshots"
    snapshot_dir.mkdir(parents=True, exist_ok=True)
    stamp = run_at.strftime("%Y%m%dT%H%M%S_%fZ")
    path = snapshot_dir / f"{stamp}.json"
    write_json(path, records)

    csv_text = render_csv(records)
    write_text(output_dir / "latest.csv", "\ufeff" + csv_text)

    paths = _snapshot_paths(snapshot_dir)
    for old_path in paths[:-retention]:
        old_path.unlink()
    return path
