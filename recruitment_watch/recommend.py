"""Opportunity filters applied to new and newly running recruitment items."""

from __future__ import annotations

import html
import math
import re
from typing import Any, Iterable


_TAG_RE = re.compile(r"<[^>]*>")


def plain_text(value: Any) -> str:
    if value is None:
        return ""
    without_tags = _TAG_RE.sub(" ", str(value))
    return html.unescape(without_tags)


def _number(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(number):
        return None
    return number


def _has_pc(record: dict[str, Any]) -> bool:
    devices = record.get("workDevices")
    if not isinstance(devices, list):
        return False
    return any(
        isinstance(device, str) and device.strip().casefold() == "pc"
        for device in devices
    )


def _matches_keywords(record: dict[str, Any], keywords: Iterable[str]) -> bool:
    domains = record.get("domains")
    if isinstance(domains, list):
        domain_text = " ".join(str(domain) for domain in domains)
    else:
        domain_text = str(domains or "")
    haystack = " ".join(
        [
            str(record.get("recruitmentName") or ""),
            domain_text,
            plain_text(record.get("description")),
        ]
    ).casefold()
    return any(keyword.casefold() in haystack for keyword in keywords)


def select_recommendations(
    current_records: list[dict[str, Any]],
    change: dict[str, Any],
    keywords: Iterable[str],
    threshold: float,
) -> list[dict[str, Any]]:
    current_by_id = {
        record["recruitmentId"]: record for record in current_records
    }
    candidates: dict[str, dict[str, Any]] = {}

    for record in change.get("added", []):
        recruitment_id = record.get("recruitmentId")
        if isinstance(recruitment_id, str):
            source = current_by_id.get(recruitment_id, record)
            candidates[recruitment_id] = source

    for status_change in change.get("statusChanged", []):
        if status_change.get("to") != "RUNNING":
            continue
        recruitment_id = status_change.get("id")
        if isinstance(recruitment_id, str) and recruitment_id in current_by_id:
            candidates[recruitment_id] = current_by_id[recruitment_id]

    keyword_list = [
        keyword for keyword in keywords if isinstance(keyword, str) and keyword
    ]
    selected = []
    for record in candidates.values():
        if str(record.get("recruitmentStatus") or "") != "RUNNING":
            continue
        if not _has_pc(record):
            continue
        hourly_max = _number(record.get("hourlyRateMax"))
        if hourly_max is None or hourly_max < threshold:
            continue
        if not _matches_keywords(record, keyword_list):
            continue
        selected += [record]

    return sorted(
        selected,
        key=lambda record: (
            -(_number(record.get("hourlyRateMax")) or 0.0),
            _number(record.get("applicationCount")) or 0.0,
            str(record.get("recruitmentName") or "").casefold(),
            record["recruitmentId"],
        ),
    )
