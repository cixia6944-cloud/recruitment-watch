from __future__ import annotations

import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from recruitment_watch.api import FetchResult
from recruitment_watch.cli import Config, build_parser, main, run
from recruitment_watch.storage import (
    SNAPSHOT_NAME_RE,
    latest_snapshot,
    write_snapshot,
)


def record(recruitment_id: str, name: str = "数据分析") -> dict:
    return {
        "recruitmentId": recruitment_id,
        "recruitmentName": name,
        "recruitmentStatus": "RUNNING",
        "projectDisplayId": "A" + recruitment_id,
        "itemType": "TEXT",
        "hourlyRateMin": 20.0,
        "hourlyRateMax": 30.0,
        "workDevices": ["PC"],
        "domains": ["数据标注"],
        "applicationCount": 1,
        "description": "<p>数据清洗</p>",
    }


def make_args(root: Path, *extra: str):
    return build_parser().parse_args(
        [
            "--out",
            str(root),
            "--report",
            str(root / "report.html"),
            *extra,
        ]
    )


class StorageTests(unittest.TestCase):
    def test_retention_keeps_latest_thirty_snapshots_and_readable_csv(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            start = datetime(2026, 11, 20, tzinfo=timezone.utc)
            for index in range(31):
                write_snapshot(
                    root,
                    [record(f"id-{index:02d}", f"数据项目 {index}")],
                    start + timedelta(microseconds=index),
                    retention=30,
                )

            json_files = sorted(
                path for path in (root / "snapshots").iterdir()
                if SNAPSHOT_NAME_RE.match(path.name)
            )
            self.assertEqual(len(json_files), 30)
            self.assertNotIn("id-00", json_files[0].read_text(encoding="utf-8"))
            self.assertIn("id-30", json_files[-1].read_text(encoding="utf-8"))
            self.assertEqual(
                json_files[-1], latest_snapshot(root / "snapshots").path
            )

            csv_text = (root / "latest.csv").read_text(encoding="utf-8-sig")
            self.assertIn("recruitmentId", csv_text)
            self.assertIn("id-30", csv_text)
            self.assertIn("数据项目 30", csv_text)


class CliTests(unittest.TestCase):
    def test_dry_run_fetches_but_writes_nothing(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            output = io.StringIO()
            config = Config(
                base_url="https://example.test/recruitment/list",
                keywords=("数据",),
                default_threshold=25,
                snapshot_retention=30,
            )
            with patch(
                "recruitment_watch.cli.load_config",
                return_value=config,
            ), patch(
                "recruitment_watch.cli.fetch_all",
                return_value=FetchResult([record("one")], 1, 1),
            ) as fetch:
                with redirect_stdout(output):
                    code = main(
                        [
                            "--dry-run",
                            "--out",
                            str(root),
                        ]
                    )

            self.assertEqual(code, 0)
            self.assertEqual(
                output.getvalue(),
                "fetched=1\ntotal_elements=1\npages=1\n",
            )
            fetch.assert_called_once_with(base_url=config.base_url)
            self.assertEqual(list(root.rglob("*")), [])

    def test_sharp_drop_refuses_all_artifacts(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            start = datetime(2026, 11, 20, 12, 0, tzinfo=timezone.utc)
            write_snapshot(
                root,
                [record(f"old-{index}") for index in range(10)],
                start,
                retention=30,
            )
            before_files = sorted(
                path.relative_to(root) for path in root.rglob("*")
                if path.is_file()
            )
            before_csv = (root / "latest.csv").read_bytes()
            config = Config(
                base_url="https://example.test/recruitment/list",
                keywords=("数据",),
                default_threshold=25,
                snapshot_retention=30,
            )
            args = make_args(root)
            output = io.StringIO()
            error = io.StringIO()

            with redirect_stdout(output), redirect_stderr(error):
                code = run(
                    args,
                    config,
                    fetcher=lambda _base_url: FetchResult(
                        [record(f"new-{index}") for index in range(4)],
                        4,
                        1,
                    ),
                    now=start + timedelta(hours=1),
                )

            self.assertEqual(code, 3)
            self.assertEqual(output.getvalue(), "")
            self.assertIn("sanity check failed", error.getvalue())
            self.assertIn("less than half", error.getvalue())
            self.assertFalse((root / "changes").exists())
            self.assertFalse((root / "report.html").exists())
            after_files = sorted(
                path.relative_to(root) for path in root.rglob("*")
                if path.is_file()
            )
            self.assertEqual(before_files, after_files)
            self.assertEqual(
                before_csv, (root / "latest.csv").read_bytes()
            )

    def test_force_continues_after_sharp_drop(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            start = datetime(2026, 11, 20, 12, 0, tzinfo=timezone.utc)
            write_snapshot(
                root,
                [record(f"old-{index}") for index in range(10)],
                start,
                retention=30,
            )
            config = Config(
                base_url="https://example.test/recruitment/list",
                keywords=("数据",),
                default_threshold=25,
                snapshot_retention=30,
            )
            args = make_args(root, "--force")
            output = io.StringIO()
            error = io.StringIO()

            with redirect_stdout(output), redirect_stderr(error):
                code = run(
                    args,
                    config,
                    fetcher=lambda _base_url: FetchResult(
                        [record("new-0")],
                        1,
                        1,
                    ),
                    now=start + timedelta(hours=1),
                )

            self.assertEqual(code, 0)
            self.assertIn("warning:", error.getvalue())
            self.assertIn("SUMMARY added=1", output.getvalue())
            self.assertEqual(len(list((root / "changes").glob("*.json"))), 1)
            self.assertTrue((root / "report.html").exists())

    def test_second_identical_run_prints_no_changes(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            config = Config(
                base_url="https://example.test/recruitment/list",
                keywords=("数据",),
                default_threshold=25,
                snapshot_retention=30,
            )
            args = make_args(root)
            records = [record("one"), record("two")]

            first_output = io.StringIO()
            with redirect_stdout(first_output):
                first_code = run(
                    args,
                    config,
                    fetcher=lambda _base_url: FetchResult(records, 2, 1),
                    now=datetime(2026, 11, 20, 12, 0, tzinfo=timezone.utc),
                )
            second_output = io.StringIO()
            with redirect_stdout(second_output):
                second_code = run(
                    args,
                    config,
                    fetcher=lambda _base_url: FetchResult(records, 2, 1),
                    now=datetime(2026, 11, 20, 12, 5, tzinfo=timezone.utc),
                )

            self.assertEqual(first_code, 0)
            self.assertIn("SUMMARY added=2", first_output.getvalue())
            self.assertEqual(second_code, 0)
            self.assertEqual(
                second_output.getvalue(),
                "SUMMARY added=0 gone=0 status=0 matched=0 total=2\n",
            )

            changes_path = sorted((root / "changes").glob("*.json"))[-1]
            changes = json.loads(
                changes_path.read_text(encoding="utf-8")
            )
            self.assertEqual(changes["added"], [])
            self.assertEqual(changes["gone"], [])
            self.assertEqual(changes["statusChanged"], [])
            self.assertEqual(changes["total"], 2)
            self.assertTrue((root / "report.html").exists())


if __name__ == "__main__":
    unittest.main()
