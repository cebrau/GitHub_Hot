"""Push the weekly GitHub trending top N to Discord through a webhook.

Usage:
    python notify_discord.py                    # latest snapshot, top 10
    python notify_discord.py --date 2026-12-07  # a given snapshot
Needs DISCORD_WEBHOOK_URL in the environment; without it nothing is sent.
"""
from __future__ import annotations

import argparse
import os
import sqlite3
import sys
import time
from pathlib import Path

import requests

DEFAULT_DB = Path(__file__).parent / "data" / "github_trending.db"
DESCRIPTION_LIMIT = 300
# A Discord message holds at most 10 embeds.
EMBEDS_PER_MESSAGE = 10
# GitHub's dark grey, so these cards stand apart from Product Hunt's orange ones.
GITHUB_COLOR = 0x24292F
WEBHOOK_USERNAME = "GitHub 每週熱門"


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
