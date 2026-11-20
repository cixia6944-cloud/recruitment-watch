from __future__ import annotations

import unittest
from datetime import datetime, timezone

from recruitment_watch.changes import build_changes
from recruitment_watch.cli import render_summary
from recruitment_watch.recommend import plain_text, select_recommendations
from recruitment_watch.report import render_report


def record(
    recruitment_id: str,
    name: str,
    *,
    status: str = "RUNNING",
    rate_max: float | None = 30.0,
    devices: tuple[str, ...] = ("PC",),
    domains: tuple[str, ...] = (),
    description: str = "",
    applications: int = 0,
) -> dict:
    return {
        "recruitmentId": recruitment_id,
        "recruitmentName": name,
        "recruitmentStatus": status,
        "projectDisplayId": "A" + recruitment_id,
        "projectName": "Project " + recruitment_id,
        "projectId": "project-" + recruitment_id,
        "itemType": "TEXT",
        "paymentType": "BY_COUNT",
        "hourlyRateMin": 20.0,
        "hourlyRateMax": rate_max,
        "workDevices": list(devices),
        "domains": list(domains),
        "applicationCount": applications,
        "description": description,
    }


class ChangeTests(unittest.TestCase):
    def test_added_gone_and_status_change(self):
        previous = [
            record("keep", "Keep", status="PAUSE"),
            record("gone", "Gone"),
            record("same", "Same"),
        ]
        current = [
            record("keep", "Keep renamed", status="RUNNING"),
            record("same", "Same"),
            record("new", "New"),
        ]
        change = build_changes(
            previous,
            current,
            datetime(2026, 11, 20, 14, 0, tzinfo=timezone.utc),
        )

        self.assertEqual(set(change), {
            "runAt", "added", "gone", "statusChanged", "total"
        })
        self.assertEqual(
            [item["recruitmentId"] for item in change["added"]], ["new"]
        )
        self.assertEqual(
            [item["recruitmentId"] for item in change["gone"]], ["gone"]
        )
        self.assertEqual(
            change["statusChanged"],
            [{
                "id": "keep",
                "name": "Keep renamed",
                "from": "PAUSE",
                "to": "RUNNING",
            }],
        )
        self.assertEqual(change["total"], 3)
        self.assertEqual(change["runAt"], "2026-11-20T14:00:00Z")


class RecommendationTests(unittest.TestCase):
    def test_threshold_is_inclusive(self):
        included = record("high", "数据标注", rate_max=25.0)
        excluded = record("low", "Python 数据标注", rate_max=24.99)
        change = {"added": [included, excluded], "statusChanged": []}

        selected = select_recommendations(
            [included, excluded], change, ["数据"], 25
        )

        self.assertEqual(
            [item["recruitmentId"] for item in selected], ["high"]
        )

    def test_keywords_cover_name_domains_and_stripped_html(self):
        by_name = record("name", "Agent 数据项目")
        by_domain = record("domain", "普通招募", domains=("模型评测",))
        by_html = record(
            "html",
            "普通招募",
            description="<p>面向 <strong>Agent</strong> 的语料清洗</p>",
        )
        miss = record("miss", "视觉设计", description="<p>绘制插画</p>")
        change = {
            "added": [by_name, by_domain, by_html, miss],
            "statusChanged": [],
        }

        selected = select_recommendations(
            [by_name, by_domain, by_html, miss],
            change,
            ["agent", "模型", "清洗"],
            25,
        )

        self.assertEqual(
            {item["recruitmentId"] for item in selected},
            {"name", "domain", "html"},
        )
        self.assertEqual(
            plain_text("<p>Agent &amp; 语料</p>"), " Agent & 语料 "
        )

    def test_app_only_is_excluded_but_pc_is_included(self):
        pc = record("pc", "数据标注", devices=("iPad", "PC"))
        app = record("app", "数据标注", devices=("APP",))
        change = {"added": [pc, app], "statusChanged": []}

        selected = select_recommendations([pc, app], change, ["数据"], 25)

        self.assertEqual(
            [item["recruitmentId"] for item in selected], ["pc"]
        )

    def test_promoted_running_record_is_recommended(self):
        promoted = record(
            "promoted", "后端数据平台", status="RUNNING", rate_max=80
        )
        paused = record("paused", "数据项目", status="PAUSE", rate_max=80)
        change = {
            "added": [],
            "statusChanged": [
                {
                    "id": "promoted",
                    "name": "后端数据平台",
                    "from": "PAUSE",
                    "to": "RUNNING",
                }
            ],
        }

        selected = select_recommendations(
            [promoted, paused], change, ["数据"], 25
        )

        self.assertEqual(
            [item["recruitmentId"] for item in selected], ["promoted"]
        )


class SummaryAndReportTests(unittest.TestCase):
    def test_no_changes_summary_is_exact(self):
        change = {
            "runAt": "2026-11-20T14:00:00Z",
            "added": [],
            "gone": [],
            "statusChanged": [],
            "total": 224,
        }
        self.assertEqual(
            render_summary(change, []),
            "SUMMARY added=0 gone=0 status=0 matched=0 total=224",
        )

    def test_summary_has_one_record_per_line(self):
        promoted = record("promoted", "后端数据平台", rate_max=80)
        gone = record("old", "旧数据项目", rate_max=40)
        change = {
            "runAt": "2026-11-20T14:00:00Z",
            "added": [promoted],
            "gone": [gone],
            "statusChanged": [{
                "id": "promoted",
                "name": "后端数据平台",
                "from": "PAUSE",
                "to": "RUNNING",
            }],
            "total": 224,
        }
        summary = render_summary(change, [promoted])
        lines = summary.splitlines()

        self.assertEqual(
            lines[0],
            "SUMMARY added=1 gone=1 status=1 matched=1 total=224",
        )
        self.assertEqual(
            lines[1],
            "MATCH Apromoted 后端数据平台 20-80/时 申请0 TEXT —",
        )
        self.assertEqual(
            lines[2],
            "NEW Apromoted 后端数据平台 20-80/时 申请0 TEXT —",
        )
        self.assertEqual(
            lines[3],
            "GONE Aold 旧数据项目 20-40/时 申请0 TEXT —",
        )
        self.assertEqual(len(lines), 4)

    def test_report_is_self_contained_and_added_list_is_closed(self):
        added = record("new", "Agent 数据清洗", rate_max=50, applications=3)
        change = {
            "runAt": "2026-11-20T14:00:00Z",
            "added": [added],
            "gone": [],
            "statusChanged": [],
            "total": 1,
        }
        report = render_report(
            datetime(2026, 11, 20, 14, 0, tzinfo=timezone.utc),
            change,
            [added],
        )

        self.assertIn("<!doctype html>", report)
        self.assertIn("全部新增", report)
        self.assertIn("<details>", report)
        self.assertNotIn("<details open", report)
        self.assertNotIn("http://", report)
        self.assertNotIn("https://", report)
        self.assertNotIn("<script", report)


if __name__ == "__main__":
    unittest.main()
