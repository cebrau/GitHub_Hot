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
