"""
Tests for the invite map's activity numbers: the message searches (with
their adaptive pacing and background refresh), the 1-100 score, the colour gradients, and
rendering.
"""

import io
import time
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from PIL import Image

from cogs import introductions
from cogs.introductions import (
    Introductions,
    _activity_scores,
    _days_colour,
    _gradient,
    _score_colour,
    _stat_parts,
)

GUILD_ID = 1
NOW = datetime(2026, 12, 13, tzinfo=timezone.utc)

GREEN, RED = _gradient(0.0), _gradient(1.0)


class FakeHTTP:
    """
    Stands in for the search request: answers from a list of
    ``(author_id, timestamp, has_image)`` messages, newest first.
    """

    def __init__(self, messages, *, not_ready=0, limited=0, fail_for=(),
                 indexing=False):
        self.messages = messages
        self.not_ready = not_ready  # answer 202 "index not ready" this often
        self.limited = limited  # answer 429 this often
        self.fail_for = set(fail_for)
        self.indexing = indexing
        self.calls = []

    async def request(self, session, guild_id, params):
        assert guild_id == GUILD_ID
        self.calls.append(params)
        if self.limited:
            self.limited -= 1
            return 429, {"message": "You are being rate limited.",
                         "retry_after": 0.01, "global": False}
        if self.not_ready:
            self.not_ready -= 1
            return 202, {"message": "Index not yet available. Try again later",
                         "code": 110000, "documents_indexed": 0, "retry_after": 0.01}
        query = dict(params)
        author = int(query["author_id"])
        if author in self.fail_for:
            return 403, {"message": "Missing Access", "code": 50001}
        hits = sorted(
            (m for m in self.messages
             if m[0] == author and (query.get("has") != "image" or m[2])),
            key=lambda m: m[1], reverse=True,
        )
        return 200, {
            "total_results": len(hits),
            "doing_deep_historical_index": self.indexing,
            "messages": [[{"timestamp": hits[0][1].isoformat()}]] if hits else [],
        }


@pytest.fixture(autouse=True)
def no_search_spacing(monkeypatch):
    monkeypatch.setattr(introductions, "SEARCH_INTERVAL", 0)
    monkeypatch.setattr(introductions, "SEARCH_INTERVAL_MIN", 0)


def make_cog(http, db=None, members=None):
    """A cog over fake search results; ``members`` are the user ids still in
    the server (default: everyone)."""
    logger = SimpleNamespace(
        warning=lambda *a, **k: None,
        info=lambda *a, **k: None,
        exception=lambda *a, **k: None,
    )
    guild = SimpleNamespace(
        id=GUILD_ID,
        get_member=lambda uid: (
            SimpleNamespace(id=uid) if members is None or uid in members else None
        ),
    )
    bot = SimpleNamespace(
        logger=logger,
        database=db,
        get_guild=lambda gid: guild if gid == GUILD_ID else None,
    )
    cog = Introductions(bot)
    cog._search_request = http.request
    return cog


async def activity(cog, user_ids):
    """Search the members (letting the background search finish) and return
    ``(stats, complete)`` like the map gets them."""
    await cog._get_activity(GUILD_ID, user_ids)
    await cog._activity_tasks[GUILD_ID]
    stats, missing, _ = await cog._get_activity(GUILD_ID, user_ids)
    await cog._activity_tasks[GUILD_ID]
    return stats, missing == 0


class TestScores:
    def test_top_member_scores_100(self):
        scores = _activity_scores({
            1: {"messages": 10_000, "image_messages": 0},
            2: {"messages": 100, "image_messages": 0},
            3: {"messages": 0, "image_messages": 0},
        })
        assert scores[1] == 100
        assert scores[2] == 51  # log scale: 100 of 10,000 is about halfway
        assert scores[3] == 1

    def test_image_messages_weigh_more(self):
        scores = _activity_scores({
            1: {"messages": 1000, "image_messages": 0},
            2: {"messages": 100, "image_messages": 0},
            3: {"messages": 100, "image_messages": 50},
        })
        assert scores[3] > scores[2]

    def test_empty(self):
        assert _activity_scores({}) == {}


class TestColours:
    @pytest.mark.parametrize("days", [0, 3, 7])
    def test_recent_is_green(self, days):
        assert _days_colour(days) == GREEN

    @pytest.mark.parametrize("days", [100, 101, 5000])
    def test_old_is_red(self, days):
        assert _days_colour(days) == RED

    def test_in_between_is_a_gradient(self):
        middle = _days_colour(26)
        assert middle not in (GREEN, RED)
        # Redder than a fortnight, greener than two months.
        assert _days_colour(14)[0] <= middle[0] <= _days_colour(60)[0]

    def test_score_colours(self):
        assert _score_colour(100) == GREEN
        assert _score_colour(1) == RED


class TestSearch:
    async def test_counts_messages_images_and_last_post(self, db):
        http = FakeHTTP([
            (1, NOW - timedelta(days=9), False),
            (1, NOW - timedelta(days=2), True),
            (1, NOW - timedelta(days=30), True),
            (1, NOW - timedelta(days=1), False),
        ])
        stats, complete = await activity(make_cog(http, db), [1])
        assert complete
        assert stats[1]["messages"] == 4
        assert stats[1]["image_messages"] == 2
        assert stats[1]["last_posted"] == NOW - timedelta(days=1)
        assert ("include_nsfw", "true") in http.calls[0]

    async def test_no_messages_skips_image_search(self, db):
        http = FakeHTTP([])
        stats, _ = await activity(make_cog(http, db), [5])
        assert stats[5]["messages"] == 0 and stats[5]["last_posted"] is None
        assert len(http.calls) == 1

    async def test_retries_while_index_builds(self, db):
        http = FakeHTTP([(1, NOW, False)], not_ready=2)
        stats, complete = await activity(make_cog(http, db), [1])
        assert complete and stats[1]["messages"] == 1

    async def test_gives_up_on_a_member_whose_index_never_arrives(self, db):
        http = FakeHTTP([(1, NOW, False)], not_ready=100)
        stats, complete = await activity(make_cog(http, db), [1])
        assert stats == {} and not complete

    async def test_failed_member_is_left_out(self, db):
        http = FakeHTTP([(1, NOW, False), (2, NOW, False)], fail_for={2})
        stats, complete = await activity(make_cog(http, db), [1, 2])
        assert set(stats) == {1} and not complete

    async def test_recent_results_are_reused(self, db):
        http = FakeHTTP([(1, NOW, False)])
        cog = make_cog(http, db)
        await activity(cog, [1])
        calls = len(http.calls)
        stats, complete = await activity(cog, [1])
        assert complete and stats[1]["messages"] == 1
        assert len(http.calls) == calls

    async def test_command_stops_waiting_but_search_carries_on(
        self, db, monkeypatch
    ):
        monkeypatch.setattr(introductions, "ACTIVITY_WAIT", 0)
        cog = make_cog(FakeHTTP([(1, NOW, False)]), db)
        stats, missing, searching = await cog._get_activity(GUILD_ID, [1])
        assert stats == {} and missing == 1 and searching
        await cog._activity_tasks[GUILD_ID]
        assert (await db.get_member_activity(GUILD_ID))[1]["messages"] == 1

    async def test_under_a_week_old_only_new_members_are_searched(self, db):
        fetched = datetime.now(timezone.utc) - timedelta(days=6)
        await db.set_member_activity(
            GUILD_ID, 1,
            {"messages": 7, "image_messages": 0, "last_posted": NOW}, fetched,
        )
        http = FakeHTTP([(1, NOW, False), (2, NOW, False)])
        stats, complete = await activity(make_cog(http, db), [1, 2])
        assert complete
        assert stats[1]["messages"] == 7  # kept, not re-searched
        assert stats[2]["messages"] == 1  # new member, searched
        assert {dict(call)["author_id"] for call in http.calls} == {"2"}

    async def test_stale_stats_are_used_then_refreshed(self, db):
        old = datetime.now(timezone.utc) - timedelta(days=8)
        await db.set_member_activity(
            GUILD_ID, 1,
            {"messages": 7, "image_messages": 0, "last_posted": NOW}, old,
        )
        cog = make_cog(FakeHTTP([(1, NOW, False)]), db)
        stats, missing, _ = await cog._get_activity(GUILD_ID, [1])
        assert missing == 0 and stats[1]["messages"] == 7  # no waiting
        await cog._activity_tasks[GUILD_ID]
        assert (await db.get_member_activity(GUILD_ID))[1]["messages"] == 1

    async def test_searches_are_spaced_out(self, db, monkeypatch):
        monkeypatch.setattr(introductions, "SEARCH_INTERVAL", 0.05)
        http = FakeHTTP([(1, NOW, True)])
        started = time.monotonic()
        await activity(make_cog(http, db), [1, 2])
        # 3 searches (member 2 has no messages, so no image search): 2 gaps.
        assert len(http.calls) == 3
        assert time.monotonic() - started >= 0.1

    async def test_rate_limit_slows_down_then_recovers(self, db, monkeypatch):
        monkeypatch.setattr(introductions, "SEARCH_INTERVAL", 0.01)
        http = FakeHTTP([(1, NOW, False)], limited=2)
        cog = make_cog(http, db)
        stats, complete = await activity(cog, [1])
        assert complete and stats[1]["messages"] == 1
        assert cog._rate_limited == 2
        assert cog._search_interval == pytest.approx(0.01 * 1.5 * 1.5)

        # A long run of successes narrows the gap again.
        await activity(cog, list(range(100, 100 + 10)))
        assert cog._search_interval < 0.01 * 1.5 * 1.5

    async def test_gives_up_when_always_rate_limited(self, db):
        http = FakeHTTP([(1, NOW, False)], limited=100)
        stats, complete = await activity(make_cog(http, db), [1])
        assert stats == {} and not complete

    async def test_reports_deep_indexing(self, db):
        http = FakeHTTP([(1, NOW, False)], indexing=True)
        cog = make_cog(http, db)
        await activity(cog, [1])
        assert cog._indexing[GUILD_ID]


class TestRendering:
    def info(self):
        return {
            "id:1": {"label": "Zoey", "avatar": None, "present": True},
            "id:2": {"label": "Gem", "avatar": None, "present": True},
            "id:3": {"label": "Quiet", "avatar": None, "present": False},
            "name:bob": {"label": "bob", "avatar": None, "present": False},
        }

    def test_attach_activity(self):
        info = self.info()
        Introductions._attach_activity(info, {
            1: {"messages": 500, "image_messages": 10, "last_posted": NOW - timedelta(days=3)},
            2: {"messages": 5, "image_messages": 0, "last_posted": NOW - timedelta(days=200)},
        }, NOW)
        assert info["id:1"]["days"] == 3 and info["id:1"]["score"] == 100
        assert info["id:2"]["days"] == 200 and 1 < info["id:2"]["score"] < 100
        assert "score" not in info["id:3"]  # no stats: no numbers
        assert "score" not in info["name:bob"]
        texts = [text for text, _, _ in _stat_parts(info["id:1"])]
        assert texts == ["3d", "100"]
        assert _stat_parts(info["id:3"]) == []

    def test_never_posted(self):
        info = self.info()
        Introductions._attach_activity(info, {
            1: {"messages": 50, "image_messages": 0, "last_posted": NOW},
            3: {"messages": 0, "image_messages": 0, "last_posted": None},
        }, NOW)
        assert info["id:3"]["days"] is None and info["id:3"]["score"] == 1
        assert _stat_parts(info["id:3"])[0][0] == "–"

    def test_no_stats_shows_no_numbers(self):
        info = self.info()
        Introductions._attach_activity(info, {}, NOW)
        assert all("score" not in node for node in info.values())
        assert _stat_parts(info["id:1"]) == []

    def test_html_and_png_show_numbers(self):
        info = self.info()
        Introductions._attach_activity(info, {
            1: {"messages": 50, "image_messages": 0, "last_posted": NOW - timedelta(days=3)},
        }, NOW)
        children = {"id:1": ["id:2"]}
        keep = {"id:1": True, "id:2": True}
        page = Introductions._render_html("Kennel", children, ["id:1"], info, keep, {})
        assert 'title="Days since last message">3d</span>' in page
        assert "days since last message" in page

        rows = [
            {"key": "id:1", "depth": 0, "parent": None, "badge": 1, "stub": False},
            {"key": "id:2", "depth": 1, "parent": 0, "badge": 0, "stub": False},
        ]
        png = Introductions._render_png("Zoey's tree", rows, info, {})
        assert Image.open(io.BytesIO(png)).size[0] >= 480


class TestCsvRows:
    def test_rows_follow_the_images(self):
        info = {
            "id:1": {"label": "Zoey", "avatar": None, "present": True},
            "id:2": {"label": "Gem", "avatar": None, "present": True},
            "id:3": {"label": "Arty", "avatar": None, "present": True},
            "name:bob": {"label": "bob", "avatar": None, "present": False},
            "id:4": {"label": "Solo", "avatar": None, "present": True},
        }
        Introductions._attach_activity(info, {
            1: {"messages": 50, "image_messages": 0, "last_posted": NOW - timedelta(days=3)},
            2: {"messages": 0, "image_messages": 0, "last_posted": None},
        }, NOW)
        children = {"id:1": ["id:2"], "name:bob": ["id:3"]}
        roots = ["id:1", "id:4", "name:bob"]
        keep = {key: True for key in info}
        groups = Introductions._split_forest(children, roots, info, keep)
        rows = Introductions._csv_rows(children, groups, info)
        # Equal-sized trees go alphabetically, then the people with no
        # recorded invitees.
        assert rows == [
            ["bob", "", "", "", "", ""],
            ["Arty", "3", "bob", "", "", ""],
            ["Zoey", "1", "", "", 3, 100],
            ["Gem", "2", "Zoey", "1", "", 1],
            ["Solo", "4", "", "", "", ""],
        ]


class TestBackgroundRefresh:
    async def store(self, db, uid, age):
        await db.set_member_activity(
            GUILD_ID, uid,
            {"messages": 7, "image_messages": 0, "last_posted": NOW},
            datetime.now(timezone.utc) - age,
        )

    async def test_refreshes_week_old_stats_in_active_servers(self, db):
        await db.set_activity_usage(GUILD_ID, datetime.now(timezone.utc) - timedelta(days=20))
        await self.store(db, 1, timedelta(days=8))
        await self.store(db, 2, timedelta(days=2))
        http = FakeHTTP([(1, NOW, False), (2, NOW, False)])
        cog = make_cog(http, db)
        await cog._refresh_stale_servers()
        await cog._activity_tasks[GUILD_ID]
        stored = await db.get_member_activity(GUILD_ID)
        assert stored[1]["messages"] == 1  # refreshed
        assert stored[2]["messages"] == 7  # still current
        assert {dict(call)["author_id"] for call in http.calls} == {"1"}

    async def test_pauses_when_the_map_is_unused_for_a_month(self, db):
        await db.set_activity_usage(GUILD_ID, datetime.now(timezone.utc) - timedelta(days=31))
        await self.store(db, 1, timedelta(days=60))
        cog = make_cog(FakeHTTP([(1, NOW, False)]), db)
        await cog._refresh_stale_servers()
        assert GUILD_ID not in cog._activity_tasks

    async def test_nothing_to_do_when_all_current(self, db):
        await db.set_activity_usage(GUILD_ID, datetime.now(timezone.utc))
        await self.store(db, 1, timedelta(days=1))
        cog = make_cog(FakeHTTP([]), db)
        await cog._refresh_stale_servers()
        assert GUILD_ID not in cog._activity_tasks

    async def test_departed_members_are_deleted_not_refreshed(self, db):
        await db.set_activity_usage(GUILD_ID, datetime.now(timezone.utc))
        await self.store(db, 1, timedelta(days=8))
        await self.store(db, 2, timedelta(days=8))
        http = FakeHTTP([(1, NOW, False), (2, NOW, False)])
        cog = make_cog(http, db, members={1})
        await cog._refresh_stale_servers()
        await cog._activity_tasks[GUILD_ID]
        assert set(await db.get_member_activity(GUILD_ID)) == {1}
        assert {dict(call)["author_id"] for call in http.calls} == {"1"}

    async def test_leaving_deletes_stats(self, db):
        await self.store(db, 1, timedelta(days=1))
        cog = make_cog(FakeHTTP([]), db)
        await cog.on_member_remove(
            SimpleNamespace(id=1, guild=SimpleNamespace(id=GUILD_ID))
        )
        assert await db.get_member_activity(GUILD_ID) == {}
