"""Command-line orchestration for recruitment-watch."""

from __future__ import annotations

import argparse
import json
import math
import sys
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urlsplit

from .api import FetchError, FetchResult, fetch_all
from .changes import build_changes
from .recommend import select_recommendations
from .report import render_report
from .storage import (
    SnapshotError,
    latest_snapshot,
    write_json,
    write_snapshot,
    write_text,
)


BASE_DIR = Path(__file__).resolve().parent.parent
DEFAULT_CONFIG = BASE_DIR / "config.json"
DEFAULT_OUT_DIR = BASE_DIR / "data"
DEFAULT_REPORT_PATH = BASE_DIR / "report.html"
SANITY_RATIO = 0.5


class ConfigError(RuntimeError):
    """Raised when config.json is missing or invalid."""


@dataclass(frozen=True)
class Config:
    base_url: str
    keywords: tuple[str, ...]
    default_threshold: float
    snapshot_retention: int


def load_config(path: Path) -> Config:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise ConfigError(f"config file not found: {path}") from exc
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ConfigError(f"cannot read config file {path}: {exc}") from exc

    if not isinstance(payload, dict):
        raise ConfigError("config.json must contain a JSON object")

    raw_base_url = payload.get("base_url")
    if not isinstance(raw_base_url, str) or not raw_base_url.strip():
        raise ConfigError(
            "config.json: base_url is not configured; set it to the target "
            "recruitment endpoint URL before running"
        )
    base_url = raw_base_url.strip()
    parsed_base_url = urlsplit(base_url)
    if (
        parsed_base_url.scheme not in ("http", "https")
        or not parsed_base_url.netloc
    ):
        raise ConfigError(
            "config.json: base_url must be an absolute http:// or https:// URL"
        )

    raw_keywords = payload.get("keywords")
    if not isinstance(raw_keywords, list) or not raw_keywords:
        raise ConfigError("config.json keywords must be a non-empty array")
    keywords = []
    for item in raw_keywords:
        if not isinstance(item, str) or not item.strip():
            raise ConfigError(
                "config.json keywords must contain non-empty strings"
            )
        keywords += [item.strip()]

    threshold = payload.get("default_threshold")
    if isinstance(threshold, bool) or not isinstance(threshold, (int, float)):
        raise ConfigError("config.json default_threshold must be a number")
    threshold = float(threshold)
    if not math.isfinite(threshold) or threshold < 0:
        raise ConfigError(
            "config.json default_threshold must be a finite non-negative number"
        )

    retention = payload.get("snapshot_retention")
    if isinstance(retention, bool) or not isinstance(retention, int):
        raise ConfigError("config.json snapshot_retention must be an integer")
    if retention < 1:
        raise ConfigError("config.json snapshot_retention must be at least 1")

    return Config(
        base_url=base_url,
        keywords=tuple(keywords),
        default_threshold=threshold,
        snapshot_retention=retention,
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="recruitment-watch",
        description=(
            "Track changes on a recruitment board and report "
            "PC-friendly opportunities."
        ),
    )
    parser.add_argument(
        "--config",
        type=Path,
        default=DEFAULT_CONFIG,
        help=f"config file (default: {DEFAULT_CONFIG})",
    )
    parser.add_argument(
        "--threshold",
        type=float,
        default=None,
        help="minimum hourlyRateMax for recommendations (config default is used otherwise)",
    )
    parser.add_argument(
        "--dry-run",
        "--fetch-only",
        dest="dry_run",
        action="store_true",
        help="fetch the full listing, compare nothing, and write nothing",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="continue when the new snapshot is below half of the previous one",
    )
    parser.add_argument(
        "--out",
        type=Path,
        default=DEFAULT_OUT_DIR,
        help=f"output directory for snapshots and changes (default: {DEFAULT_OUT_DIR})",
    )
    parser.add_argument(
        "--report",
        type=Path,
        default=DEFAULT_REPORT_PATH,
        help=f"HTML report path (default: {DEFAULT_REPORT_PATH})",
    )
    return parser


def _one_line(value: Any) -> str:
    if value is None:
        return ""
    return (
        str(value)
        .replace("\r", " ")
        .replace("\n", " ")
        .replace("\t", " ")
        .strip()
    )


def _summary_number(value: Any) -> str:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return "—"
    if not math.isfinite(number):
        return "—"
    if number.is_integer():
        return str(int(number))
    return f"{number:.2f}".rstrip("0").rstrip(".")


def _summary_rate(record: dict[str, Any]) -> str:
    low = _summary_number(record.get("hourlyRateMin"))
    high = _summary_number(record.get("hourlyRateMax"))
    if low == "—" and high == "—":
        return "—"
    if low == "—":
        return f"≤{high}/时"
    if high == "—":
        return f"≥{low}/时"
    return f"{low}-{high}/时"


def _summary_domains(record: dict[str, Any]) -> str:
    domains = record.get("domains")
    if isinstance(domains, list):
        text = ",".join(
            str(domain).strip()
            for domain in domains
            if domain not in (None, "")
        )
    else:
        text = str(domains or "").strip()
    return _one_line(text) or "—"


def _summary_entry(prefix: str, record: dict[str, Any]) -> str:
    return " ".join(
        [
            prefix,
            _one_line(record.get("projectDisplayId")) or "—",
            _one_line(record.get("recruitmentName")) or "—",
            _summary_rate(record),
            f"申请{_one_line(record.get('applicationCount')) or '—'}",
            _one_line(record.get("itemType")) or "—",
            _summary_domains(record),
        ]
    )


def render_summary(
    change: dict[str, Any],
    recommendations: list[dict[str, Any]],
) -> str:
    added = change.get("added", [])
    gone = change.get("gone", [])
    status_changed = change.get("statusChanged", [])
    lines = [
        "SUMMARY "
        f"added={len(added)} gone={len(gone)} "
        f"status={len(status_changed)} matched={len(recommendations)} "
        f"total={change['total']}"
    ]
    for record in recommendations:
        lines += [_summary_entry("MATCH", record)]
    for record in added:
        lines += [_summary_entry("NEW", record)]
    for record in gone:
        lines += [_summary_entry("GONE", record)]
    return "\n".join(lines)


def run(
    args: argparse.Namespace,
    config: Config,
    *,
    fetcher: Callable[[str], FetchResult] = fetch_all,
    now: datetime | None = None,
) -> int:
    run_at = now or datetime.now(timezone.utc)
    threshold = config.default_threshold if args.threshold is None else args.threshold
    if threshold < 0 or not math.isfinite(threshold):
        print(
            "invalid data: --threshold must be a finite non-negative number",
            file=sys.stderr,
        )
        return 2

    fetched = fetcher(config.base_url)
    previous = latest_snapshot(args.out / "snapshots")
    sharp_drop = bool(
        previous
        and len(fetched.records) < len(previous.records) * SANITY_RATIO
    )

    if sharp_drop and not args.force:
        print(
            "sanity check failed: fetched "
            f"{len(fetched.records)} records, less than half of the previous "
            f"snapshot ({len(previous.records)} records); refusing to write "
            "any artifacts (rerun with --force to continue)",
            file=sys.stderr,
        )
        return 3
    if sharp_drop and args.force:
        print(
            "warning: snapshot count dropped sharply; --force is writing "
            "the result anyway",
            file=sys.stderr,
        )

    change = build_changes(
        previous.records if previous else [],
        fetched.records,
        run_at,
    )
    recommendations = select_recommendations(
        fetched.records,
        change,
        config.keywords,
        threshold,
    )

    snapshot_path = write_snapshot(
        args.out,
        fetched.records,
        run_at,
        config.snapshot_retention,
    )
    write_json(
        args.out / "changes" / f"{snapshot_path.stem}.json",
        change,
    )
    report = render_report(run_at, change, recommendations)
    write_text(args.report, report)

    print(render_summary(change, recommendations))
    return 0


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)

    try:
        config = load_config(args.config)
        if args.dry_run:
            result = fetch_all(base_url=config.base_url)
            print(f"fetched={len(result.records)}")
            print(f"total_elements={result.total_elements}")
            print(f"pages={result.total_pages}")
            return 0
        return run(args, config)
    except (ConfigError, FetchError, SnapshotError, ValueError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
