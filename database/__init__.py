"""
Copyright © Krypton 2019-Present - https://github.com/kkrypt0nn (https://krypton.ninja)
Description:
🐍 A simple template to start to code your own and personalized Discord bot in Python

Version: 6.5.0
"""

import json
from datetime import date, datetime

import aiosqlite


class DatabaseManager:
    def __init__(self, *, connection: aiosqlite.Connection) -> None:
        self.connection = connection

    # ------------------------------------------------------------------ #
    # Leaderboard cache (shared by the gauntle/foodguessr/catfishing cogs)
    # ------------------------------------------------------------------ #

    async def upsert_leaderboard_result(
        self,
        game: str,
        channel_id: int,
        message_id: int,
        author_id: int,
        author_name: str,
        played_on: date,
        payload: dict,
    ) -> None:
        """
        Store (or overwrite) a single parsed leaderboard result.

        Keyed on (game, message_id), so re-scanning a message or reacting to an
        edit updates the existing row instead of creating a duplicate.
        """
        await self.connection.execute(
            "INSERT INTO leaderboard_results "
            "(game, channel_id, message_id, author_id, author_name, played_on, payload) "
            "VALUES (?, ?, ?, ?, ?, ?, ?) "
            "ON CONFLICT(game, message_id) DO UPDATE SET "
            "channel_id=excluded.channel_id, author_id=excluded.author_id, "
            "author_name=excluded.author_name, played_on=excluded.played_on, "
            "payload=excluded.payload",
            (
                game,
                str(channel_id),
                str(message_id),
                str(author_id),
                author_name,
                played_on.isoformat(),
                json.dumps(payload),
            ),
        )
        await self.connection.commit()

    async def delete_leaderboard_result(self, game: str, message_id: int) -> None:
        """Remove a cached result (e.g. its message was deleted or edited away)."""
        await self.connection.execute(
            "DELETE FROM leaderboard_results WHERE game=? AND message_id=?",
            (game, str(message_id)),
        )
        await self.connection.commit()

    async def get_leaderboard_results(
        self, game: str, channel_id: int, start_iso: str, end_iso: str
    ) -> list[dict]:
        """
        Return the cached results for a channel whose played-on date falls in
        the half-open range ``[start_iso, end_iso)`` (ISO date strings).
        """
        rows = await self.connection.execute(
            "SELECT author_id, author_name, played_on, payload, message_id "
            "FROM leaderboard_results "
            "WHERE game=? AND channel_id=? AND played_on >= ? AND played_on < ? "
            "ORDER BY played_on ASC",
            (game, str(channel_id), start_iso, end_iso),
        )
        async with rows as cursor:
            result = await cursor.fetchall()
        return [
            {
                "author_id": int(row[0]),
                "author_name": row[1],
                "played_on": date.fromisoformat(row[2]),
                "payload": json.loads(row[3]),
                "message_id": int(row[4]),
            }
            for row in result
        ]

    async def get_channel_games(self, channel_id: int, since_iso: str) -> list[str]:
        """
        Return the games with cached results in a channel played on or after
        ``since_iso`` (an ISO date string).
        """
        rows = await self.connection.execute(
            "SELECT DISTINCT game FROM leaderboard_results "
            "WHERE channel_id=? AND played_on >= ?",
            (str(channel_id), since_iso),
        )
        async with rows as cursor:
            result = await cursor.fetchall()
        return [row[0] for row in result]

    async def clear_leaderboard_game(self, game: str) -> int:
        """
        Drop all cached results and scan state for a game.

        Used to invalidate the cache after the parsing logic changes: the next
        leaderboard command re-scans each channel from scratch and re-parses
        everything under the new rules. Returns the number of result rows removed.
        """
        cursor = await self.connection.execute(
            "DELETE FROM leaderboard_results WHERE game=?", (game,)
        )
        removed = cursor.rowcount
        await self.connection.execute(
            "DELETE FROM leaderboard_scan WHERE game=?", (game,)
        )
        await self.connection.commit()
        return removed

    async def set_puzzle_info(self, game: str, puzzle: int, payload: dict) -> None:
        """Store (or overwrite) fetched per-puzzle info for a game."""
        await self.connection.execute(
            "INSERT INTO puzzle_info (game, puzzle, payload) VALUES (?, ?, ?) "
            "ON CONFLICT(game, puzzle) DO UPDATE SET payload=excluded.payload",
            (game, puzzle, json.dumps(payload)),
        )
        await self.connection.commit()

    async def get_puzzle_info(self, game: str) -> dict[int, dict]:
        """Return all stored per-puzzle info for a game: puzzle -> payload."""
        rows = await self.connection.execute(
            "SELECT puzzle, payload FROM puzzle_info WHERE game=?", (game,)
        )
        async with rows as cursor:
            result = await cursor.fetchall()
        return {int(row[0]): json.loads(row[1]) for row in result}

    async def set_krillion_link(self, user_id: int, username: str) -> bool:
        """
        Link a Discord user to a Krillion username (replacing any earlier
        link of theirs). Returns False if another user already has it.
        """
        username = username.lower()
        rows = await self.connection.execute(
            "SELECT user_id FROM krillion_links WHERE username=?", (username,)
        )
        async with rows as cursor:
            row = await cursor.fetchone()
        if row is not None and int(row[0]) != user_id:
            return False
        await self.connection.execute(
            "INSERT INTO krillion_links (user_id, username) VALUES (?, ?) "
            "ON CONFLICT(user_id) DO UPDATE SET username=excluded.username",
            (str(user_id), username),
        )
        await self.connection.commit()
        return True

    async def delete_krillion_link(self, user_id: int) -> str | None:
        """
        Remove a user's Krillion link. Their stored answers are kept, and are
        treated like any unlinked friend's: stored, never shown. Returns the
        username that was unlinked, or None.
        """
        links = await self.get_krillion_links()
        username = links.get(user_id)
        if username is None:
            return None
        await self.connection.execute(
            "DELETE FROM krillion_links WHERE user_id=?", (str(user_id),)
        )
        await self.connection.commit()
        return username

    async def rename_krillion_friend(self, old: str, new: str) -> int:
        """
        Move one Krillion friend's stored days from an old username to a new
        one (after a rename on the site). Days the new name already has are
        left alone. Returns how many days moved.
        """
        old, new = old.lower(), new.lower()
        cursor = await self.connection.execute(
            "UPDATE krillion_friend_answers SET username=? WHERE username=? "
            "AND puzzle NOT IN "
            "(SELECT puzzle FROM krillion_friend_answers WHERE username=?)",
            (new, old, new),
        )
        await self.connection.commit()
        return cursor.rowcount

    async def get_krillion_links(self) -> dict[int, str]:
        """Return every Krillion link: Discord user id -> lowercased username."""
        rows = await self.connection.execute(
            "SELECT user_id, username FROM krillion_links"
        )
        async with rows as cursor:
            result = await cursor.fetchall()
        return {int(row[0]): row[1] for row in result}

    async def set_krillion_friend_answers(
        self, puzzle: int, username: str, payload: dict
    ) -> None:
        """Store (or overwrite) one friend's answers for one Krillion day."""
        await self.connection.execute(
            "INSERT INTO krillion_friend_answers (puzzle, username, payload) "
            "VALUES (?, ?, ?) ON CONFLICT(puzzle, username) "
            "DO UPDATE SET payload=excluded.payload",
            (puzzle, username.lower(), json.dumps(payload)),
        )
        await self.connection.commit()

    async def strip_krillion_friend_prompts(self) -> int:
        """
        One-off cleanup: drop the per-round prompt text older rows stored (it's
        read from the daily archive now). Returns how many rows changed.
        """
        rows = await self.connection.execute(
            "SELECT puzzle, username, payload FROM krillion_friend_answers "
            "WHERE payload LIKE '%\"prompt\"%'"
        )
        async with rows as cursor:
            result = await cursor.fetchall()
        changed = 0
        for puzzle, username, raw in result:
            payload = json.loads(raw)
            rounds = payload.get("answers")
            if not isinstance(rounds, list):
                continue
            payload["answers"] = [
                {k: v for k, v in r.items() if k != "prompt"} if isinstance(r, dict) else r
                for r in rounds
            ]
            await self.connection.execute(
                "UPDATE krillion_friend_answers SET payload=? "
                "WHERE puzzle=? AND username=?",
                (json.dumps(payload), puzzle, username),
            )
            changed += 1
        await self.connection.commit()
        return changed

    async def get_krillion_friend_answers(self) -> dict[int, dict[str, dict]]:
        """Return all stored friends' answers: puzzle -> username -> payload."""
        rows = await self.connection.execute(
            "SELECT puzzle, username, payload FROM krillion_friend_answers"
        )
        async with rows as cursor:
            result = await cursor.fetchall()
        found: dict[int, dict[str, dict]] = {}
        for puzzle, username, payload in result:
            found.setdefault(int(puzzle), {})[username] = json.loads(payload)
        return found

    async def set_autopost(self, game: str, channel_id: int, enabled: bool) -> None:
        """Opt a channel in or out of the monthly automatic leaderboard post."""
        if enabled:
            await self.connection.execute(
                "INSERT OR IGNORE INTO leaderboard_autopost (game, channel_id) "
                "VALUES (?, ?)",
                (game, str(channel_id)),
            )
        else:
            await self.connection.execute(
                "DELETE FROM leaderboard_autopost WHERE game=? AND channel_id=?",
                (game, str(channel_id)),
            )
        await self.connection.commit()

    async def get_autopost_channels(self, game: str) -> list[int]:
        """Return the channels opted in to monthly auto-posts for a game."""
        rows = await self.connection.execute(
            "SELECT channel_id FROM leaderboard_autopost WHERE game=?", (game,)
        )
        async with rows as cursor:
            result = await cursor.fetchall()
        return [int(row[0]) for row in result]

    async def record_autopost(
        self, game: str, channel_id: int, kind: str, period: str, message_id: int
    ) -> None:
        """Note that an automatic post (daily or monthly) went out."""
        await self.connection.execute(
            "INSERT OR REPLACE INTO autopost_log "
            "(game, channel_id, kind, period, message_id) VALUES (?, ?, ?, ?, ?)",
            (game, str(channel_id), kind, period, str(message_id)),
        )
        await self.connection.commit()

    async def has_autopost(
        self, game: str, channel_id: int, kind: str, period: str
    ) -> bool:
        """Whether that automatic post already went out in that channel."""
        rows = await self.connection.execute(
            "SELECT 1 FROM autopost_log "
            "WHERE game=? AND channel_id=? AND kind=? AND period=?",
            (game, str(channel_id), kind, period),
        )
        async with rows as cursor:
            return await cursor.fetchone() is not None

    async def get_autopost_games(self, channel_id: int) -> list[str]:
        """Return the games a channel is opted in to monthly auto-posts for."""
        rows = await self.connection.execute(
            "SELECT game FROM leaderboard_autopost WHERE channel_id=?",
            (str(channel_id),),
        )
        async with rows as cursor:
            result = await cursor.fetchall()
        return [row[0] for row in result]

    # ------------------------------------------------------------------ #
    # Introductions / invite map (all keyed by server so data stays siloed)
    # ------------------------------------------------------------------ #

    async def set_intro_channel(self, server_id: int, channel_id: int) -> None:
        """Remember which channel holds a server's introduction messages."""
        await self.connection.execute(
            "INSERT INTO intro_channels (server_id, channel_id) VALUES (?, ?) "
            "ON CONFLICT(server_id) DO UPDATE SET channel_id=excluded.channel_id",
            (str(server_id), str(channel_id)),
        )
        await self.connection.commit()

    async def get_intro_channel(self, server_id: int) -> int | None:
        """Return a server's introduction channel id, or None if unset."""
        rows = await self.connection.execute(
            "SELECT channel_id FROM intro_channels WHERE server_id=?",
            (str(server_id),),
        )
        async with rows as cursor:
            row = await cursor.fetchone()
        return int(row[0]) if row is not None else None

    async def set_invite_alias(self, server_id: int, alias: str, target: str) -> None:
        """Map an unresolved "invited by" text to a target ('id:...' or 'name:...')."""
        await self.connection.execute(
            "INSERT INTO invite_aliases (server_id, alias, target) VALUES (?, ?, ?) "
            "ON CONFLICT(server_id, alias) DO UPDATE SET target=excluded.target",
            (str(server_id), alias, target),
        )
        await self.connection.commit()

    async def get_invite_aliases(self, server_id: int) -> dict[str, str]:
        """Return a server's alias map: normalized text -> target key."""
        rows = await self.connection.execute(
            "SELECT alias, target FROM invite_aliases WHERE server_id=?",
            (str(server_id),),
        )
        async with rows as cursor:
            result = await cursor.fetchall()
        return {row[0]: row[1] for row in result}

    async def set_invite_override(
        self, server_id: int, member_id: int, inviter: str | None
    ) -> None:
        """
        Manually pin a member's inviter ('id:...', 'name:...', or None for
        "explicitly nobody"). Wins over whatever their intro message says.
        """
        await self.connection.execute(
            "INSERT INTO invite_overrides (server_id, member_id, inviter) "
            "VALUES (?, ?, ?) "
            "ON CONFLICT(server_id, member_id) DO UPDATE SET inviter=excluded.inviter",
            (str(server_id), str(member_id), inviter),
        )
        await self.connection.commit()

    async def delete_invite_override(self, server_id: int, member_id: int) -> None:
        """Remove a manual override, returning the member to automatic resolution."""
        await self.connection.execute(
            "DELETE FROM invite_overrides WHERE server_id=? AND member_id=?",
            (str(server_id), str(member_id)),
        )
        await self.connection.commit()

    async def get_invite_overrides(self, server_id: int) -> dict[int, str | None]:
        """Return a server's overrides: member id -> inviter target (or None)."""
        rows = await self.connection.execute(
            "SELECT member_id, inviter FROM invite_overrides WHERE server_id=?",
            (str(server_id),),
        )
        async with rows as cursor:
            result = await cursor.fetchall()
        return {int(row[0]): row[1] for row in result}

    async def set_member_activity(
        self, server_id: int, user_id: int, stats: dict, fetched_at: datetime
    ) -> None:
        """
        Store (or overwrite) a member's searched message stats: ``messages``,
        ``image_messages`` and ``last_posted`` (aware datetime or None).
        """
        last = stats["last_posted"]
        await self.connection.execute(
            "INSERT INTO member_activity (server_id, user_id, messages, "
            "image_messages, last_posted, fetched_at) VALUES (?, ?, ?, ?, ?, ?) "
            "ON CONFLICT(server_id, user_id) DO UPDATE SET "
            "messages=excluded.messages, image_messages=excluded.image_messages, "
            "last_posted=excluded.last_posted, fetched_at=excluded.fetched_at",
            (
                str(server_id),
                str(user_id),
                stats["messages"],
                stats["image_messages"],
                last.isoformat() if last else None,
                fetched_at.isoformat(),
            ),
        )
        await self.connection.commit()

    async def get_member_activity(self, server_id: int) -> dict[int, dict]:
        """
        Return a server's stored member stats: user id -> {"messages",
        "image_messages", "last_posted" (aware datetime or None), "fetched_at"}.
        """
        rows = await self.connection.execute(
            "SELECT user_id, messages, image_messages, last_posted, fetched_at "
            "FROM member_activity WHERE server_id=?",
            (str(server_id),),
        )
        async with rows as cursor:
            result = await cursor.fetchall()
        return {
            int(row[0]): {
                "messages": row[1],
                "image_messages": row[2],
                "last_posted": datetime.fromisoformat(row[3]) if row[3] else None,
                "fetched_at": datetime.fromisoformat(row[4]),
            }
            for row in result
        }

    async def delete_member_activity(self, server_id: int, user_ids) -> None:
        """Forget members' stored stats (e.g. they left the server)."""
        await self.connection.executemany(
            "DELETE FROM member_activity WHERE server_id=? AND user_id=?",
            [(str(server_id), str(uid)) for uid in user_ids],
        )
        await self.connection.commit()

    async def set_activity_usage(self, server_id: int, when: datetime) -> None:
        """Note that a server just used the invite map's activity numbers."""
        await self.connection.execute(
            "INSERT INTO activity_usage (server_id, last_used) VALUES (?, ?) "
            "ON CONFLICT(server_id) DO UPDATE SET last_used=excluded.last_used",
            (str(server_id), when.isoformat()),
        )
        await self.connection.commit()

    async def get_activity_usage(self) -> dict[int, datetime]:
        """Return when each server last used the activity numbers."""
        rows = await self.connection.execute(
            "SELECT server_id, last_used FROM activity_usage"
        )
        async with rows as cursor:
            result = await cursor.fetchall()
        return {int(row[0]): datetime.fromisoformat(row[1]) for row in result}

    async def get_leaderboard_scan(self, game: str, channel_id: int):
        """
        Return ``(newest_id, oldest_after)`` describing how much of a channel has
        been scanned for a game, or ``(None, None)`` if it's never been scanned.
        """
        rows = await self.connection.execute(
            "SELECT newest_id, oldest_after FROM leaderboard_scan "
            "WHERE game=? AND channel_id=?",
            (game, str(channel_id)),
        )
        async with rows as cursor:
            row = await cursor.fetchone()
        if row is None:
            return None, None
        newest_id = int(row[0]) if row[0] is not None else None
        return newest_id, row[1]

    async def get_leaderboard_channels(self, game: str) -> list[int]:
        """Return every channel a game's cache has been initialised in."""
        rows = await self.connection.execute(
            "SELECT channel_id FROM leaderboard_scan "
            "WHERE game=? AND oldest_after IS NOT NULL",
            (game,),
        )
        async with rows as cursor:
            result = await cursor.fetchall()
        return [int(row[0]) for row in result]

    async def set_leaderboard_scan(
        self, game: str, channel_id: int, newest_id: int | None, oldest_after: str | None
    ) -> None:
        """Persist a channel's scan progress for a game."""
        await self.connection.execute(
            "INSERT INTO leaderboard_scan (game, channel_id, newest_id, oldest_after) "
            "VALUES (?, ?, ?, ?) "
            "ON CONFLICT(game, channel_id) DO UPDATE SET "
            "newest_id=excluded.newest_id, oldest_after=excluded.oldest_after",
            (
                game,
                str(channel_id),
                str(newest_id) if newest_id is not None else None,
                oldest_after,
            ),
        )
        await self.connection.commit()
