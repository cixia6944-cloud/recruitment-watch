# Recruitment Board Watch

> **Archived:** This repository has been archived and superseded by
> [cixia6944-cloud/job-watch](https://github.com/cixia6944-cloud/job-watch),
> which provides a superset of this tool's functionality with a generic
> Source/Scorer/Notifier architecture and CI tests. This repository is kept for
> historical reference.

A personal-use change monitor for a recruitment board. It stores complete
snapshots, compares each run with the previous snapshot, and highlights newly
available PC work that matches a configurable keyword list.

This is a general-purpose template. It ships with no real site details; set
`base_url` in `config.json` before running. The tool is not an official client,
SDK, or affiliated service.

## What It Does

- Fetches every page of a recruitment listing with a 30-second request timeout.
- Retries a failed page twice; a page that still fails aborts the complete run.
- Validates pagination metadata, duplicate IDs, and the declared total.
- Saves a raw snapshot and a readable CSV after every successful run.
- Compares against the immediately preceding snapshot, not a calendar-day file.
- Produces a change report and a single-file dark HTML dashboard.
- Recommends PC opportunities that pass a pay threshold and keyword filter.
- Refuses to write artifacts when the listing count drops below half of the
  previous snapshot unless `--force` is supplied.

## Requirements

- Windows
- Python 3.11.9 (tested)
- Git Bash, PowerShell, or another terminal that can run Python

There are no third-party dependencies. No `requirements.txt`, package install,
or virtual environment is needed; the project uses only the Python standard
library.

## Setup

1. Copy or clone this project to a local directory.
2. Open `config.json`.
3. Set `base_url` to the full URL of the recruitment listing endpoint you are
   authorized to monitor.
4. Adjust the keyword list, default threshold, or snapshot retention if needed.

The tool is intended for a publicly accessible recruitment listing. The URL must
be an absolute `http://` or `https://` endpoint. Provider-specific endpoint
details, request schema, and authentication behavior are intentionally not
documented in this repository.

An empty `base_url` is an explicit configuration error; the program will not
silently target a default site.

## Run

From Git Bash:

```bash
cd /c/path/to/recruitment-watch
python --version
python -m recruitment_watch
```

`python monitor.py` is also available as a convenience shortcut.

A normal run does all of the following:

1. Fetches every page with a 30-second per-request timeout and two retries per
   page.
2. Reconciles every page against `totalElements` and rejects duplicate IDs or a
   partial result.
3. Compares the complete result with the newest existing snapshot on disk.
4. Writes a snapshot, readable CSV, change JSON, and HTML report.
5. Prints a plain-text summary to stdout.

The first run compares against an empty baseline, so every current listing is
reported as added. Later runs compare against the immediately preceding
snapshot, regardless of calendar date.

Useful flags:

```bash
python -m recruitment_watch                # full run
python -m recruitment_watch --dry-run      # fetch only; no diff and no writes
python -m recruitment_watch --fetch-only   # alias for --dry-run
python -m recruitment_watch --threshold 30 # override the config threshold
python -m recruitment_watch --out data     # choose the data output directory
python -m recruitment_watch --force        # continue after a confirmed sharp drop
```

`--dry-run` prints only:

```text
fetched=<count>
total_elements=<count>
pages=<count>
```

## Output

| Path | Contents |
| --- | --- |
| `data/snapshots/<timestamp>Z.json` | Raw `results` array for one complete fetch |
| `data/latest.csv` | Readable copy of the newest snapshot |
| `data/changes/<timestamp>.json` | Diff against the previous snapshot |
| `report.html` | Self-contained dark HTML report |

Snapshot retention defaults to 30 and is configurable. Older raw snapshots are
pruned after each successful write. `--out DIR` relocates the three `data/`
artifacts beneath `DIR`; the HTML report remains at `report.html` unless
`--report` is supplied.

The CSV columns are:

```text
recruitmentId, projectDisplayId, recruitmentName, status, itemType,
hourlyRateMin, hourlyRateMax, devices, domains, applicationCount
```

Each change JSON file has this shape:

```json
{
  "runAt": "2026-11-20T14:30:00Z",
  "added": [],
  "gone": [],
  "statusChanged": [
    {"id": "...", "name": "...", "from": "PAUSE", "to": "RUNNING"}
  ],
  "total": 224
}
```

`added` and `gone` contain the full corresponding records. `total` is the
number of records in the current complete snapshot.

## Recommendations

Recommendations are selected only from newly added records and records whose
status changed to `RUNNING`. A record must satisfy all four conditions:

- Status is `RUNNING`.
- `workDevices` contains `PC`.
- `hourlyRateMax` is greater than or equal to the threshold.
- At least one configured keyword occurs in the title, domains, or
  HTML-stripped description. Matching is case-insensitive.

The default threshold is 25. The HTML report shows each recommendation's project
ID, title, hourly rate range, application count, item type, and domains.

## Configuration

Edit `config.json` to set the endpoint, keyword list, default threshold, or
snapshot retention. The shipped values are:

```json
{
  "base_url": "",
  "keywords": [
    "数据", "标注", "评测", "Agent", "爬虫", "采集", "模型", "代码",
    "算法", "Python", "前端", "后端", "文本", "语料", "清洗",
    "prompt", "提示词"
  ],
  "default_threshold": 25,
  "snapshot_retention": 30
}
```

Keywords are plain substrings. No regular expressions are used.

## Safety Check

If a fetch returns less than half (`0.5`) of the previous snapshot's record
count, the run refuses to write any snapshot, CSV, change JSON, or report. It
prints the reason to stderr and exits with code `3`.

Use `--force` only after confirming that the drop is real. Fetch and validation
errors always exit nonzero and never produce a partial snapshot.

## stdout Contract

Every successful run starts with one summary line:

```text
SUMMARY added=<count> gone=<count> status=<count> matched=<count> total=<count>
```

If nothing changed, that is the only stdout line:

```text
SUMMARY added=0 gone=0 status=0 matched=0 total=224
```

When there are changes, stdout adds one line per matching opportunity, followed
by one line per addition and one line per removal:

```text
SUMMARY added=3 gone=2 status=1 matched=2 total=224
MATCH A10001 示例数据标注 30-45/时 申请12 TEXT 数据
MATCH A10002 示例模型评测 40-60/时 申请8 MODEL 评测
NEW A10003 示例文本采集 25-30/时 申请3 TEXT 采集
GONE A09999 已结束示例项目 20-25/时 申请9 TEXT 其它
```

`MATCH`, `NEW`, and `GONE` each contain the project display ID, title, hourly
rate range, application count, item type, and domains. Diagnostics go to
stderr, so stdout stays machine readable. Status changes contribute to the
`status` count.

## Tests

The tests are fully offline and use `unittest` from the standard library:

```bash
cd /c/path/to/recruitment-watch
python -m unittest discover -s tests -v
```

`tests/fixtures/page1.json` is a sanitized saved response with synthetic
candidate fields and placeholder descriptions. `tests/fixtures/page2.json` is a
hand-built second page used to verify pagination without network access.
Coverage includes page concatenation and count validation, retry exhaustion,
add/remove/status-change detection, threshold behavior, keyword matching, PC
filtering, the sharp-drop safety refusal, snapshot retention, dry-run behavior,
and the self-contained HTML report.

## Schedule Three Runs Per Day

The following PowerShell block registers one task with three local-time daily
triggers at 09:00, 15:00, and 21:00. Replace the two placeholder paths before
running it, and use the same Windows account that should own the task:

```powershell
$Repo = 'C:\path\to\recruitment-watch'
$python = 'C:\path\to\python.exe'
$action = New-ScheduledTaskAction `
  -Execute $python `
  -Argument '-m recruitment_watch' `
  -WorkingDirectory $Repo
$triggers = @('09:00', '15:00', '21:00') | ForEach-Object {
  New-ScheduledTaskTrigger -Daily -At $_
}
$principal = New-ScheduledTaskPrincipal `
  -UserId "$env:USERDOMAIN\$env:USERNAME" `
  -LogonType Interactive `
  -RunLevel Limited

Register-ScheduledTask `
  -TaskName 'Recruitment Board Watch' `
  -Action $action `
  -Trigger $triggers `
  -Principal $principal `
  -Description 'Personal recruitment board change monitor.' `
  -Force
```

Check the registered triggers with:

```powershell
(Get-ScheduledTask -TaskName 'Recruitment Board Watch').Triggers |
  Select-Object StartBoundary
```

The task uses the current user's interactive session so it can reach the
network. If the machine is asleep or logged out at a scheduled time, that
trigger will not run.

## Layout

```text
recruitment-watch/
  .gitignore
  LICENSE
  README.md
  monitor.py
  config.json
  recruitment_watch/
    __main__.py        `python -m recruitment_watch` entry point
    api.py             paged fetch and response validation
    changes.py         previous/current diff by recruitmentId
    recommend.py       threshold, device, and keyword filters
    report.py          single-file dark HTML report
    storage.py         snapshots, CSV, retention
    cli.py             CLI, safety check, stdout summary
  tests/
    fixtures/
      page1.json       sanitized saved response
      page2.json       hand-built pagination fixture
    test_api.py
    test_logic.py
    test_storage_cli.py
  data/                generated at runtime (not committed)
  report.html          generated at runtime
```

## License

MIT. See `LICENSE`.
