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
