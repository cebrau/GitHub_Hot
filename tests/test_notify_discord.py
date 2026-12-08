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
