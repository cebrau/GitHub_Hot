# 每週熱門榜推送 Discord Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 每週排程存好熱門榜後,把前 10 名推到 Discord(跟 Product_Hunt 同一個頻道)。

**Architecture:** 新增獨立的 `notify_discord.py`,只讀 SQLite、組 Discord embed、送 webhook,不碰抓取。
workflow 在「存回 repo」之後多一步跑它。推送失敗以非 0 結束讓 workflow 變紅;沒設 webhook 則略過、正常結束。

**Tech Stack:** Python 3.12、requests、sqlite3、pytest、GitHub Actions。

Spec:`docs/superpowers/specs/2026-12-08-discord-notify-design.md`
參考:`D:\ScrapyProject\Product_Hunt\notify_discord.py`

## 檔案

| 檔案 | 動作 | 負責 |
|---|---|---|
| `notify_discord.py` | 新增 | 組卡片、送 webhook、讀資料庫、CLI |
| `tests/test_notify_discord.py` | 新增 | 上面全部的測試,不連網 |
| `.github/workflows/weekly.yml` | 修改 | 最後加推送步驟 |
| `README.md` | 修改 | 寫 secret 怎麼設、怎麼本機測 |

測試指令一律從 repo 根目錄跑:`python -m pytest tests/ -q`(現有 22 個測試要繼續全過)。

---

### Task 1: 單張卡片 `build_embed`

**Files:**
- Create: `notify_discord.py`
- Create: `tests/test_notify_discord.py`

- [ ] **Step 1: 寫失敗的測試**

`tests/test_notify_discord.py`:

```python
import sqlite3

import pytest
import requests

import fetch_trending as ft
import notify_discord as nd


def make_row(rank=1, repo="octo/demo", description="A demo", language="Python",
             stars=136176, stars_this_week=5939):
    return {
        "rank": rank,
        "repo": repo,
        "description": description,
        "language": language,
        "stars": stars,
        "forks": 10,
        "stars_this_week": stars_this_week,
        "url": f"https://github.com/{repo}",
    }


def field_map(embed):
    return {f["name"]: f["value"] for f in embed["fields"]}


def test_build_embed_basic():
    embed = nd.build_embed(make_row(rank=2, repo="VoltAgent/awesome-design-md"), "2026-12-07")
    assert embed["title"] == "#2 VoltAgent/awesome-design-md"
    assert embed["url"] == "https://github.com/VoltAgent/awesome-design-md"
    assert embed["description"] == "A demo"
    assert embed["color"] == 0x24292F
    assert field_map(embed) == {"本週": "⭐ +5,939", "總星數": "136,176", "語言": "Python"}
    assert embed["footer"]["text"] == "來源:GitHub Trending • 2026-12-07"


def test_build_embed_null_description_and_language():
    embed = nd.build_embed(make_row(description=None, language=None), "2026-12-07")
    assert embed["description"] == ""
    assert "語言" not in field_map(embed)


def test_build_embed_truncates_long_description():
    embed = nd.build_embed(make_row(description="x" * 400), "2026-12-07")
    assert embed["description"] == "x" * 300 + "…"


def test_build_embed_accepts_sqlite_row(tmp_path):
    db = tmp_path / "t.db"
    ft.save_snapshot(db, "2026-12-07", [make_row()])
    con = sqlite3.connect(db)
    con.row_factory = sqlite3.Row
    row = con.execute("SELECT * FROM weekly_trending").fetchone()
    con.close()
    assert nd.build_embed(row, "2026-12-07")["title"] == "#1 octo/demo"
```

- [ ] **Step 2: 跑測試,確認失敗**

Run: `python -m pytest tests/test_notify_discord.py -q`
Expected: FAIL,`ModuleNotFoundError: No module named 'notify_discord'`

- [ ] **Step 3: 寫最少的程式**

`notify_discord.py`:

```python
"""Push the weekly GitHub trending top N to Discord through a webhook.

Usage:
    python notify_discord.py                    # latest snapshot, top 10
    python notify_discord.py --date 2026-12-07  # a given snapshot
Needs DISCORD_WEBHOOK_URL in the environment; without it nothing is sent.
"""
from __future__ import annotations

DESCRIPTION_LIMIT = 300
# GitHub's dark grey, so these cards stand apart from Product Hunt's orange ones.
GITHUB_COLOR = 0x24292F


class NotifyError(Exception):
    """Discord did not accept the message."""


def build_embed(row, snapshot_date):
    """Turn one weekly_trending row (dict or sqlite3.Row) into a Discord embed."""
    description = (row["description"] or "").strip()
    if len(description) > DESCRIPTION_LIMIT:
        description = description[:DESCRIPTION_LIMIT].rstrip() + "…"

    fields = [
        {"name": "本週", "value": f"⭐ +{row['stars_this_week']:,}", "inline": True},
        {"name": "總星數", "value": f"{row['stars']:,}", "inline": True},
    ]
    if row["language"]:
        fields.append({"name": "語言", "value": row["language"], "inline": True})

    return {
        "title": f"#{row['rank']} {row['repo']}",
        "url": row["url"],
        "description": description,
        "color": GITHUB_COLOR,
        "fields": fields,
        "footer": {"text": f"來源:GitHub Trending • {snapshot_date}"},
    }
```

- [ ] **Step 4: 跑測試,確認通過**

Run: `python -m pytest tests/ -q`
Expected: 26 passed

- [ ] **Step 5: Commit**

```bash
git add notify_discord.py tests/test_notify_discord.py
git commit -m "feat: build Discord embed for a trending repo"
```

---

### Task 2: 送出 `send_weekly_top`

**Files:**
- Modify: `notify_discord.py`
- Modify: `tests/test_notify_discord.py`

- [ ] **Step 1: 寫失敗的測試**

加到 `tests/test_notify_discord.py` 最後:

```python
class FakeResponse:
    def __init__(self, status_code=204, json_body=None, text=""):
        self.status_code = status_code
        self._json = json_body or {}
        self.text = text

    def json(self):
        return self._json


class FakePost:
    """Stands in for requests.post; replies with the given responses in order."""

    def __init__(self, *responses):
        self.responses = list(responses) or [FakeResponse()]
        self.calls = []

    def __call__(self, url, json, timeout):
        self.calls.append(json)
        if len(self.responses) > 1:
            return self.responses.pop(0)
        return self.responses[0]


def no_sleep(seconds):
    pass


def test_send_sends_top_10_in_rank_order():
    rows = [make_row(rank=r, repo=f"o/r{r}") for r in range(15, 0, -1)]
    post = FakePost()
    sent = nd.send_weekly_top("https://hook", "2026-12-07", rows, post=post, sleep=no_sleep)
    assert sent == 10
    assert len(post.calls) == 1
    payload = post.calls[0]
    assert payload["username"] == "GitHub 每週熱門"
    assert payload["content"] == "🔥 **[GitHub]** 2026-12-07 每週熱門 Top 10(本週共 15 個上榜)"
    assert [e["title"] for e in payload["embeds"]] == [f"#{r} o/r{r}" for r in range(1, 11)]


def test_send_fewer_than_10_sends_all():
    rows = [make_row(rank=r, repo=f"o/r{r}") for r in range(1, 4)]
    post = FakePost()
    assert nd.send_weekly_top("https://hook", "2026-12-07", rows, post=post, sleep=no_sleep) == 3
    assert post.calls[0]["content"] == "🔥 **[GitHub]** 2026-12-07 每週熱門 Top 3(本週共 3 個上榜)"


def test_send_more_than_10_splits_messages():
    rows = [make_row(rank=r, repo=f"o/r{r}") for r in range(1, 13)]
    post = FakePost()
    sent = nd.send_weekly_top("https://hook", "2026-12-07", rows, top_n=12, post=post, sleep=no_sleep)
    assert sent == 12
    assert len(post.calls) == 2
    assert post.calls[1]["content"] == "🔥 **[GitHub]** 2026-12-07 每週熱門(續 #11–#12)"
    assert len(post.calls[1]["embeds"]) == 2


def test_send_no_rows_sends_nothing():
    post = FakePost()
    assert nd.send_weekly_top("https://hook", "2026-12-07", [], post=post, sleep=no_sleep) == 0
    assert post.calls == []


def test_send_retries_once_on_429():
    waits = []
    post = FakePost(FakeResponse(429, {"retry_after": 2.5}), FakeResponse(204))
    sent = nd.send_weekly_top("https://hook", "2026-12-07", [make_row()], post=post, sleep=waits.append)
    assert sent == 1
    assert len(post.calls) == 2
    assert waits == [2.5]


def test_send_429_twice_raises():
    post = FakePost(FakeResponse(429, {"retry_after": 1}))
    with pytest.raises(nd.NotifyError):
        nd.send_weekly_top("https://hook", "2026-12-07", [make_row()], post=post, sleep=no_sleep)


def test_send_http_error_raises():
    post = FakePost(FakeResponse(500, text="boom"))
    with pytest.raises(nd.NotifyError, match="500"):
        nd.send_weekly_top("https://hook", "2026-12-07", [make_row()], post=post, sleep=no_sleep)


def test_send_connection_error_raises():
    def broken_post(url, json, timeout):
        raise requests.ConnectionError("down")

    with pytest.raises(nd.NotifyError, match="down"):
        nd.send_weekly_top("https://hook", "2026-12-07", [make_row()], post=broken_post, sleep=no_sleep)
```

- [ ] **Step 2: 跑測試,確認失敗**

Run: `python -m pytest tests/test_notify_discord.py -q`
Expected: 8 failed,`AttributeError: module 'notify_discord' has no attribute 'send_weekly_top'`

- [ ] **Step 3: 寫程式**

`notify_discord.py`:把 `from __future__ import annotations` 下面改成這樣(加 import 與常數):

```python
from __future__ import annotations

import time

import requests

DESCRIPTION_LIMIT = 300
# A Discord message holds at most 10 embeds.
EMBEDS_PER_MESSAGE = 10
# GitHub's dark grey, so these cards stand apart from Product Hunt's orange ones.
GITHUB_COLOR = 0x24292F
WEBHOOK_USERNAME = "GitHub 每週熱門"
```

並在 `build_embed` 後面加:

```python
def _post_message(post, sleep, webhook_url, payload):
    """POST one message; on 429 wait as told and try once more. Raises NotifyError."""
    try:
        response = post(webhook_url, json=payload, timeout=30)
        if response.status_code == 429:
            try:
                retry_after = float(response.json().get("retry_after", 5))
            except (ValueError, TypeError, AttributeError):
                retry_after = 5.0
            print(f"Discord 限流,等 {retry_after:.1f} 秒後重試", flush=True)
            sleep(retry_after)
            response = post(webhook_url, json=payload, timeout=30)
    except requests.RequestException as error:
        raise NotifyError(f"Discord 連線失敗:{error}") from error
    if response.status_code >= 300:
        raise NotifyError(f"Discord 回傳 {response.status_code}:{response.text[:200]}")


def send_weekly_top(webhook_url, snapshot_date, rows, top_n=10, post=None, sleep=None):
    """Send the top_n rows by rank; returns how many were sent. Raises NotifyError."""
    post = post or requests.post
    sleep = sleep or time.sleep
    if not rows:
        return 0

    selected = sorted(rows, key=lambda row: row["rank"])[:top_n]
    sent = 0
    for start in range(0, len(selected), EMBEDS_PER_MESSAGE):
        chunk = selected[start:start + EMBEDS_PER_MESSAGE]
        if start == 0:
            content = (
                f"🔥 **[GitHub]** {snapshot_date} 每週熱門 Top {len(selected)}"
                f"(本週共 {len(rows)} 個上榜)"
            )
        else:
            content = (
                f"🔥 **[GitHub]** {snapshot_date} 每週熱門"
                f"(續 #{start + 1}–#{start + len(chunk)})"
            )
        if start > 0:
            sleep(1)
        _post_message(post, sleep, webhook_url, {
            "username": WEBHOOK_USERNAME,
            "content": content,
            "embeds": [build_embed(row, snapshot_date) for row in chunk],
        })
        sent += len(chunk)
    return sent
```

注意:`post=None` / `sleep=None` 在函式裡才取 `requests.post` / `time.sleep`,這樣 Task 3 的測試能用 monkeypatch 換掉 `nd.requests.post`。

- [ ] **Step 4: 跑測試,確認通過**

Run: `python -m pytest tests/ -q`
Expected: 34 passed

- [ ] **Step 5: Commit**

```bash
git add notify_discord.py tests/test_notify_discord.py
git commit -m "feat: send weekly top 10 to a Discord webhook"
```

---

### Task 3: 讀資料庫 `load_snapshot` + 指令 `main`

**Files:**
- Modify: `notify_discord.py`
- Modify: `tests/test_notify_discord.py`

- [ ] **Step 1: 寫失敗的測試**

加到 `tests/test_notify_discord.py` 最後:

```python
@pytest.fixture
def db(tmp_path):
    path = tmp_path / "t.db"
    ft.save_snapshot(path, "2026-11-30", [make_row(rank=1, repo="old/one")])
    ft.save_snapshot(path, "2026-12-07", [make_row(rank=r, repo=f"new/r{r}") for r in (2, 1)])
    return path


def test_load_snapshot_latest(db):
    day, rows = nd.load_snapshot(db)
    assert day == "2026-12-07"
    assert [row["repo"] for row in rows] == ["new/r1", "new/r2"]


def test_load_snapshot_given_date(db):
    day, rows = nd.load_snapshot(db, "2026-11-30")
    assert day == "2026-11-30"
    assert [row["repo"] for row in rows] == ["old/one"]


def test_load_snapshot_unknown_date(db):
    assert nd.load_snapshot(db, "2020-01-01") == ("2020-01-01", [])


def test_load_snapshot_missing_file(tmp_path):
    assert nd.load_snapshot(tmp_path / "nope.db") == (None, [])


def test_main_without_webhook_skips(db, monkeypatch, capsys):
    monkeypatch.delenv("DISCORD_WEBHOOK_URL", raising=False)
    post = FakePost()
    monkeypatch.setattr(nd.requests, "post", post)
    assert nd.main(["--db", str(db)]) == 0
    assert post.calls == []
    assert "略過" in capsys.readouterr().out


def test_main_sends_latest(db, monkeypatch):
    monkeypatch.setenv("DISCORD_WEBHOOK_URL", "https://hook")
    post = FakePost()
    monkeypatch.setattr(nd.requests, "post", post)
    assert nd.main(["--db", str(db)]) == 0
    assert post.calls[0]["content"].startswith("🔥 **[GitHub]** 2026-12-07")


def test_main_no_data_returns_1(tmp_path, monkeypatch):
    monkeypatch.setenv("DISCORD_WEBHOOK_URL", "https://hook")
    assert nd.main(["--db", str(tmp_path / "nope.db")]) == 1


def test_main_send_failure_returns_1(db, monkeypatch, capsys):
    monkeypatch.setenv("DISCORD_WEBHOOK_URL", "https://hook")
    monkeypatch.setattr(nd.requests, "post", FakePost(FakeResponse(500, text="boom")))
    assert nd.main(["--db", str(db)]) == 1
    assert "500" in capsys.readouterr().err
```

- [ ] **Step 2: 跑測試,確認失敗**

Run: `python -m pytest tests/test_notify_discord.py -q`
Expected: 8 failed,`AttributeError: module 'notify_discord' has no attribute 'load_snapshot'`

- [ ] **Step 3: 寫程式**

`notify_discord.py` 的 import 改成:

```python
import argparse
import os
import sqlite3
import sys
import time
from pathlib import Path

import requests
```

常數區加一行:

```python
DEFAULT_DB = Path(__file__).parent / "data" / "github_trending.db"
```

檔案最後加:

```python
def load_snapshot(db_path, snapshot_date=None):
    """Return (snapshot_date, rows ordered by rank); the latest date when none is given."""
    if not Path(db_path).exists():
        return None, []
    con = sqlite3.connect(db_path)
    con.row_factory = sqlite3.Row
    try:
        if snapshot_date is None:
            snapshot_date = con.execute("SELECT MAX(snapshot_date) FROM weekly_trending").fetchone()[0]
            if snapshot_date is None:
                return None, []
        rows = con.execute(
            "SELECT * FROM weekly_trending WHERE snapshot_date = ? ORDER BY rank",
            (snapshot_date,),
        ).fetchall()
        return snapshot_date, rows
    finally:
        con.close()


def main(argv=None):
    """Send one snapshot to Discord. Returns the exit code."""
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")

    parser = argparse.ArgumentParser(description="推送每週 GitHub 熱門榜到 Discord")
    parser.add_argument("--date", help="指定 snapshot_date YYYY-MM-DD(預設 = 最新一週)")
    parser.add_argument("--top", type=int, default=10, help="推前幾名(預設 10)")
    parser.add_argument("--db", default=str(DEFAULT_DB), help="SQLite 檔案路徑")
    args = parser.parse_args(argv)

    snapshot_date, rows = load_snapshot(args.db, args.date)
    if not rows:
        print(f"查無資料(date={args.date or '最新'})", file=sys.stderr)
        return 1

    webhook_url = os.environ.get("DISCORD_WEBHOOK_URL")
    if not webhook_url:
        print("未設定 DISCORD_WEBHOOK_URL,略過 Discord 推送")
        return 0

    try:
        sent = send_weekly_top(webhook_url, snapshot_date, rows, top_n=args.top)
    except NotifyError as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    print(f"已推送 {snapshot_date} Top {sent} 到 Discord")
    return 0


if __name__ == "__main__":
    sys.exit(main())
```

- [ ] **Step 4: 跑測試,確認通過**

Run: `python -m pytest tests/ -q`
Expected: 42 passed

- [ ] **Step 5: 本機手動試跑(不送出)**

Run: `python notify_discord.py`(不設 `DISCORD_WEBHOOK_URL`)
Expected: 印 `未設定 DISCORD_WEBHOOK_URL,略過 Discord 推送`,結束碼 0

- [ ] **Step 6: Commit**

```bash
git add notify_discord.py tests/test_notify_discord.py
git commit -m "feat: notify_discord CLI reads latest snapshot from SQLite"
```

---

### Task 4: Workflow 與 README

**Files:**
- Modify: `.github/workflows/weekly.yml`(檔案最後)
- Modify: `README.md`(「GitHub 自動抓取」一節)

- [ ] **Step 1: workflow 最後加一步**

接在 `Commit database` 步驟後面(縮排與其他 step 相同):

```yaml

      # After the commit, so a Discord problem never costs us the data.
      # Without the secret the script prints a skip message and exits 0.
      - name: Notify Discord
        env:
          DISCORD_WEBHOOK_URL: ${{ secrets.DISCORD_WEBHOOK_URL }}
        run: python notify_discord.py
```

- [ ] **Step 2: README 改「GitHub 自動抓取」一節**

把 `- 不需要任何 token 或 secret。` 換成:

```markdown
- 存好資料後,把前 10 名推到 Discord(跟 Product_Hunt 同一個頻道)。
  要先設 secret `DISCORD_WEBHOOK_URL`:`gh secret set DISCORD_WEBHOOK_URL -R cebrau/GitHub_Hot`,
  再貼上 webhook 網址。沒設就只略過推送,抓取照常。推送失敗時 workflow 會變紅並寄信。
- 本機試推:設好環境變數 `DISCORD_WEBHOOK_URL` 後跑 `python notify_discord.py`
  (`--date YYYY-MM-DD` 推指定週,`--top N` 推前 N 名)。
```

- [ ] **Step 3: 跑全部測試**

Run: `python -m pytest tests/ -q`
Expected: 42 passed

- [ ] **Step 4: 提醒 Eddie 跑 `/codex-review`**(commit 前;沒把握的地方:429 重試、workflow 順序)

- [ ] **Step 5: Commit**

```bash
git add .github/workflows/weekly.yml README.md
git commit -m "ci: push weekly top 10 to Discord after saving"
```

---

### Task 5: 上線(要 Eddie 動手)

- [ ] **Step 1: Eddie push**:`! git push`
- [ ] **Step 2: Eddie 設 secret**:`! gh secret set DISCORD_WEBHOOK_URL -R cebrau/GitHub_Hot`,貼上 Product_Hunt 用的 webhook 網址
- [ ] **Step 3: 手動觸發**:`gh workflow run weekly.yml`,等它跑完 `gh run watch`
  - 注意:這會重抓當天熱門榜,並把今天的 snapshot 存進 repo(多一週資料,不影響既有資料)。
- [ ] **Step 4: 確認**:Discord 頻道出現「🔥 [GitHub] … 每週熱門 Top 10」與 10 張深灰卡片;Actions 綠燈
- [ ] **Step 5: 更新 `Progress.md`**,commit

本功能沒有畫面,不跑 `ux-build-review`。
