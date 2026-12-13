# Kennel-LeaderBot

A Discord bot that reads daily-game results ("dles") posted in your channels and turns them into monthly leaderboards. It currently tracks **Catfishing**, **FoodGuessr**, **Gauntle**, and **Krillion**, and can also parse an introductions channel to build a **"who invited whom" invite tree**.

Adapted from [Krypton's Python-Discord-Bot-Template](https://github.com/kkrypt0nn/Python-Discord-Bot-Template).

---

## Setup

### Requirements

- Python 3.12 (or Podman)
- Dependencies from `requirements.txt`: `discord.py==2.7.1`, `aiosqlite`, `aiohttp`, `pillow`, `python-dotenv`

### Discord Developer Portal

1. Create an application and bot user, and copy the bot token.
2. Under **Bot → Privileged Gateway Intents**, enable **both**:
   - **Message Content Intent** — required to read game results posted in channels.
   - **Server Members Intent** — required to show current nicknames on leaderboards.
3. Generate an OAuth2 invite link with the `bot` and `applications.commands` scopes. In the channels it works in, the bot needs at least: View Channel, Read Message History, Send Messages, and Attach Files.

### Configuration

Copy `.env.example` to `.env` and fill it in:

```env
TOKEN=your-bot-token
PREFIX=!
INVITE_LINK=your-oauth2-invite-url
```

Optional variables: `OWNER_NAME` (shown by `/botinfo`), `STATUSES` (comma-separated rotating "Playing …" statuses), `AUTOPOST_HOUR` (UTC hour, 0–23, when monthly auto-posts go out; default 8), and `KRILLION_UNLOCK_TOKEN` (a krillion.io Unlimited unlock token; lets the Krillion archiver fill in days it missed from the site's paid archive), and `KRILLION_REFRESH_TOKEN` (the bot owner's krillion.io sign-in refresh token; turns on the Krillion friends' answers features — see `.env.example` for how to get it) with `KRILLION_FIREBASE_API_KEY` (krillion.io's public Firebase web API key, needed to use that token). That's all the configuration there is — no other config files. The SQLite database (`database/database.db`) is created and migrated automatically on startup.

### Running

Directly:

```sh
pip install -r requirements.txt
python bot.py
```

Or in a container with Podman (persists the database and logs via volumes):

```sh
podman compose up --build
```

(`podman compose` needs a compose provider — `pip install podman-compose` if you don't have one. The `Containerfile`/`compose.yaml` are standard format, so Docker works too if that's what's installed.)

### First run: sync slash commands

Slash commands don't appear in Discord until they've been synced once. As the bot owner, run the **prefix** command (it isn't available as a slash command yet at this point):

```
!sync guild     # sync to the current server only (instant)
!sync global    # sync everywhere (can take up to an hour to propagate)
```

### Running the tests

```sh
pip install -r requirements-dev.txt
pytest
```

The suite covers every game's result parser (including the year/date inference edge cases), month-window resolution, the incremental scan engine and live-capture listeners (against fake channels), the invite-map resolution pipeline (inviter precedence, tree building, pruning, image splitting), and the database layer (against an in-memory SQLite database). Nothing touches Discord, so the tests run offline in under a second.

### Versioning

The bot's version lives in the `VERSION` file (shown by `/botinfo` and logged at startup). The **minor** version bumps automatically: on every push to `main`, a GitHub Action increments it and commits the bump back — so pull after pushing to pick it up locally. Bump the **major** version manually by editing the file (e.g. to `2.0`); automatic bumps then continue from there.

---

## Commands

Most commands are *hybrid*: they work both as slash commands (`/ping`) and prefix commands (`!ping`). Slash is the primary interface. In the slash UI, `month` arguments autocomplete to the last 12 months, `game` arguments autocomplete to the loaded games, and `/autopost`'s state is a fixed on/off/status choice.

### Leaderboards (anyone can use)

Each leaderboard command scans the channel it's run in, so run it in the channel where people post their results. The first run scans the channel's history and may take a moment; later runs only pick up new messages.

| Command | What it does |
|---|---|
| `/catfishing [month]` | Leaderboard for [catfishing.net](https://catfishing.net) scores posted in this channel. Ranks players by total points with days played, average, and personal best, plus a "Group best" day and a "Hardest answers" section showing globally-difficult questions someone in the channel got right. The moment posted results collectively cover all 10 of a puzzle's questions, the bot celebrates with a small emoji message in the channel. |
| `/foodguessr [month]` | Leaderboard for FoodGuessr scores posted in this channel. Ranks players by total points (best score per day if someone posts twice), with days played, average, and a "Most perfects" count of 15,000-point games. |
| `/gauntle [month]` | Leaderboard for Gauntle runs posted in this channel. Ranks every player by their fastest overall run (medals for the top 3, then `#4`, `#5`, …) and shows a per-category table with, for each of the 11 puzzle categories, the best effective time, the actual solve time with its bonus/penalty (e.g. `0:50.58 (−10s)`), and who set it. When you post a run that's a new personal best — overall time or in any category — the bot replies with a small congratulations. Just after each day's Gauntle closes (21:15 UTC; the new day starts at about 21:00 UTC, i.e. 9pm UK time in winter and 10pm in summer), if two or more people posted a run for that day, the bot posts a small team score: the sum of the fastest time anyone got in each game plus the day's lowest loading time (noted separately), how much faster that is than the day's fastest solo run, and who held how many of the bests. Each team score is recorded, so it's never posted twice, and if the bot was off at 21:15 UTC it posts the most recent missed one on startup (today's if it's past 21:15 UTC, otherwise yesterday's); for scores from before posts were recorded, it first checks the channel's last 50 messages for its own post. |
| `/krillion [month]` | Leaderboard for [Krillion](https://krillion.io) scores posted in this channel. Ranks players by total points (best score per day) with days played and average, plus each player's catch counts — 🌟 shrimp, 🏮 lanternfish, 🦑 squid. For days at least two people shared a grid, it also lists the questions the group did best and worst at on average, naming a prompt's 🌟 shrimp answer only when someone in the channel actually caught it, and on the worst questions its 🤡 too smart answer under the same rule (answers come from the bot's archive of each day's answer sheet). Pack results are ignored; only the daily game counts. Where a prompt has several 🌟 (or 🤡) answers, it's narrowed to the ones players here actually gave, when they've linked with `/krillionlink`. |
| `/krillionlink <username>` / `/krillionunlink` | Link (or unlink) your krillion.io username. The username must be on the bot owner's krillion.io friends list (re-checked with the site, at most once a minute, if it isn't on the last copy); otherwise the bot asks you to add the owner as a friend or check the spelling. Linking is your opt-in: if you're friends with the bot owner on krillion.io and have **Share my answers with friends** on, your answers show up in the daily Krillion post (in channels with Krillion auto-posts) and name your exact shrimp/too smart answers in `/mystats` and `/krillion`, always only after the day is over. Unlinking stops your answers being shown, and they're kept like any unlinked friend's (so relinking brings your history back). The site identifies friends only by username, and usernames can change, so after renaming on krillion.io just run `/krillionlink <new name>`: your stored days move to the new name, as long as the old name has left the owner's friends list and the two names never played the same day (so linking a wrong name by mistake can't take over someone else's history). The owner can `/krillionunlink <member>` someone else, e.g. if a username was claimed by the wrong person. |
| `/mystats [game]` | How *you* stack up against everyone tallied in this channel (the game sites already show plain personal stats, so this is all comparative): days you had the top result, Catfishing answers nobody else got — including your 5 hardest and 5 easiest unique solves ranked by global solve rate — your average vs the channel's, your Gauntle personal best run and per-category bests (👑 marks the ones that are the channel record) plus your best loading time, with a sum of bests that includes it, your share of the channel's FoodGuessr perfects, and a tally of your Krillion catches by answer quality plus the archived questions you caught a 🌟 shrimp or a 🤡 too smart answer on, each naming the answer (or answers, for the rare prompt with more than one — narrowed to your own answer if you've linked with `/krillionlink`). Covers everything cached for this channel, across all games unless you name one. Long catch lists are shortened with a "+N more" line if the message would go over Discord's length limit, cutting the longest list first so short ones stay whole. |

The optional `month` argument accepts formats like `June`, `Jun 2026`, `2026-06`, or `6`. If omitted, it defaults to the **previous** calendar month (or the current month when run on its last day).

For a message to be counted, it just needs to contain the game's standard share text — see [Recognized message formats](#recognized-message-formats) below.

### Invite map (owner-only, in-server only)

These build a tree of who invited whom, based on people's posts in an introductions channel (lines like `Name -`, `Invited by -`, etc.).

| Command | What it does |
|---|---|
| `/introchannel <channel>` | Tell the bot which channel holds this server's introductions. Do this first. |
| `/invitemap` | Scan the intro channel and post the invite tree: a summary embed, an interactive HTML file (collapsible tree with a filter box), and PNG diagram images. Large branches are split across multiple images. After each name are two colour-coded numbers: days since their last message (green up to a week, red past 100 days) and a lifetime activity score from 1 to 100. |
| `/invitecsv` | Export everyone on the invite map as a CSV file, in the same order as the images: name, user id, inviter's name and id, days since their last message, and activity score. Blank where there isn't a value (e.g. people with no Discord account, or no activity numbers). |
| `/whois` | List "invited by" names the bot couldn't match to a real user, so you can fix them with `/identify`. |
| `/uninvited` | List current members with no recorded inviter, each with the reason (no intro / intro doesn't say / unresolved name) and a suggested fix. |
| `/identify <alias> <target>` | Teach the bot that a written name means a specific user — e.g. someone wrote "invited by Batty" and Batty is `@battery`. |
| `/setinviter <member> <inviter>` | Manually pin a member's inviter, overriding their intro. `inviter` can be a user, a name, `none` (explicitly nobody), or `auto` (remove the override and go back to automatic resolution). |

### General utilities (anyone can use)

| Command | What it does |
|---|---|
| `/help` | List all commands, grouped by category. Commands you can't use where you're asking (owner-only, server-only in DMs) are hidden. |
| `/ping` | Show the bot's latency. |
| `/botinfo` | Show bot/owner/version info. |
| `/invite` | DM you the bot's invite link. |
| Right-click a message → **Apps → Remove spoilers** | Repost the message's text with `\|\|spoiler\|\|` markers stripped (shown only to you). |
| Right-click a user → **Apps → Grab ID** | Show that user's Discord ID (shown only to you). |

### Bot administration (owner-only)

| Command | What it does |
|---|---|
| `!sync <global\|guild>` | Register slash commands with Discord (prefix-only — see [First run](#first-run-sync-slash-commands)). |
| `!unsync <global\|guild>` | Remove registered slash commands. |
| `/load <cog>` / `/unload <cog>` / `/reload <cog>` | Load, unload, or hot-reload a cog by name (e.g. `gauntle`). |
| `/rebuild [game]` | Wipe the cached results for one game (or all games if omitted) so the next leaderboard command re-scans and re-parses the channel history from scratch. Use after changing a cog's parsing rules. |
| `/import <game> <channel>` | One-off: scan another channel's full history and merge its results for a game into *this* channel's data — for when results used to be posted somewhere else. Re-running is safe (keyed by message, nothing duplicates), but the source channel isn't tracked afterwards, and `/rebuild` wipes imported rows along with the rest (re-run `/import` after). |
| `/autopost <on\|off\|status> [game]` | Run in a channel to opt it in or out of automatic month-end posts: on the 1st of each month the bot posts the finished month's final leaderboard there for the chosen game (or all games if omitted). `status` shows the channel's current opt-ins. For Krillion, the channel also gets a post each morning with the previous day's answers from linked members who shared that day's result in the channel (only when at least two did), drawn as a table image in krillion.io's own style (its deep-sea palette and VT323 pixel font, bundled in `assets/fonts` under the SIL Open Font License): one row per prompt, one column per player (ordered by the day's total), each answer coloured in the site's own text colour for its tier, with a legend of the tier emojis ([Twemoji](https://github.com/jdecked/twemoji) graphics by Twitter, Inc. and other contributors, CC-BY 4.0, bundled in `assets/emoji`). |
| `/backup` | Take a database snapshot immediately (one also runs automatically every day). |
| `/say <message>` | Make the bot repeat a message. |
| `/embed <message>` | Make the bot repeat a message inside an embed. |
| `/shutdown` | Shut the bot down. |

### Recognized message formats

- **Catfishing**: the standard share text — a score line like `#723 - 4/10` plus the result grid, either the emoji grid (ten 🐈/🐟/🥚) or the letter grid (ten `C`/`F`/`E` characters).
- **FoodGuessr**: the standard share text containing `Total score: X / 15,000` or `I got X on the FoodGuessr Daily!`; a bare four-line paste of total + three round scores also works.
- **Gauntle**: the standard share text — the header line `I ran the June 18th Gauntlet in X minutes and Y seconds!` plus the per-category lines like `🟩 Sudoku: 0:52.24 (−10s)`.
- **Krillion**: the standard share text — a `Krillion #47 🦐` header, the score on its own line, and optionally the 7-emoji result grid — a comment after the grid on the same line is fine (⬛ 0, 🫧 10, 🤡 15 "too smart", 🐟 30, 🦑 60, 🏮 85, 🌟 100). A bare `#47` + score also works, and so do archive replays of past days (`Krillion ⟲ #99 🦐`), which count like a regular share. Pack results (an emoji between "Krillion" and the number, e.g. `Krillion 🎬 #1 🦐`) are deliberately not counted.
- **Introductions**: a post with at least two labelled lines such as `Name - ...`, `Pronouns - ...`, `Invited by - ...` (formatting is tolerant of bullets/markdown); a freeform message containing "invited by X" also works if a name can be inferred.

---

## How it works

### Architecture

The entry point is `bot.py`, which builds a `discord.py` `commands.Bot` with the message-content and members intents, configures logging (colorized console plus a rotating file log in `logs/discord.log`), and auto-loads **every** `.py` file in `cogs/` as an extension — dropping a new file into `cogs/` is all it takes to add a feature. Commands are declared as *hybrid commands*, so each one is registered both as a slash command and a prefix command from a single definition. Errors like cooldowns and missing permissions are handled centrally in `bot.py` with user-facing embeds; anything unexpected is logged with its traceback and reported to the user as a generic error.

The cogs are:

- `cogs/general.py` — the utility commands and context menus.
- `cogs/owner.py` — sync/cog management/`/rebuild`/`/shutdown`/`/say`.
- `cogs/catfishing.py`, `cogs/foodguessr.py`, `cogs/gauntle.py`, `cogs/krillion.py`, `cogs/introductions.py` — the five "leaderboard" cogs, all built on a shared engine.
- `cogs/autopost.py` — the `/autopost` opt-in command and the daily task behind the automatic month-end posts.
- `cogs/stats.py` — the `/mystats` command; it only gathers and presents, each game cog computes its own comparisons.
- `cogs/backup.py` — daily database snapshots and the `/backup` command.

### The leaderboard engine (`leaderboard/base.py`)

All four leaderboard cogs subclass `LeaderboardCog`, which handles everything except the actual parsing. A subclass only needs to set a `GAME` name (which namespaces its rows in the database) and implement one method:

```python
def parse(content, posted_on) -> (played_on, payload) | None
```

It receives a message's text and returns the date the game was played plus a JSON payload of whatever the cog wants to store (score, times, intro fields, …), or `None` if the message isn't a result.

The engine provides:

- **Incremental scanning** (`_sync_channel`). Per channel and per game, the database remembers the newest message seen and how far back history has been scanned. The first command run in a channel scans the needed history; every later run only fetches messages newer than the last one seen, plus a one-off backfill if an older month is requested (with a 2-day buffer before the month start to catch boundary posts).
- **Live capture**. `on_message`, `on_raw_message_edit`, and `on_raw_message_delete` listeners keep the cache current in real time — new results are stored as they're posted, and edited or deleted messages update or remove their cached rows. (Live capture starts for a channel once a leaderboard command has been run there at least once.)
- **Month resolution** (`_resolve_window`). Turns the free-text `month` argument into a concrete date window, defaulting to the previous month.
- **Name resolution** (`_resolve_names`). Leaderboards display members' *current* server nicknames via the member cache (falling back to an API fetch, and finally to the name stored at post time).

Cog-specific twists on top of this:

- **Catfishing** doesn't trust post dates. Because puzzles are numbered daily, it statistically infers a puzzle-number→date anchor from the whole channel and derives every result's true date from its puzzle number — so late or backfilled posts land in the right month. It also calls the public `catfishing.net` API to find each day's globally hardest questions for the "Hardest answers" field. Those per-puzzle solve rates are stored in `puzzle_info`, so a restart doesn't mean re-fetching them, and an hourly task re-fetches each stored puzzle once it's 24 hours old and again at 7 days old (a puzzle comes out at midnight UTC+14), while its global stats are still settling. catfishing.net rate-limits (HTTP 429) clients that go too fast, so requests are throttled: at most 3 at once across all commands, and batches of more than 10 pause 2 seconds after each request (~1.4 requests/s), so a cold `/mystats` takes longer (about a minute and a half for ~100 puzzles, once) instead of tripping the limit. If it's rate-limited anyway, every fetch pauses for the site's `Retry-After` (or 15s) and retries up to 3 times. Failed fetches are logged with the HTTP status. And it hooks live capture: the message that completes the group's 10/10 coverage of a puzzle triggers an immediate emoji-only celebration post — only for live messages (history scans never replay old completions) and only for the completing message, so it can't fire twice for the same puzzle.
- **Krillion** dates results the same way Catfishing does — shares carry a day number, not a date, so the shared puzzle-number anchor attributes each result to its real day. The 7-emoji grid is authoritative for the score when present; the bare `#day` + score form is validated strictly (0–700, multiple of 5, whole message) so ordinary chat can't match, and pack shares are rejected because the pack emoji breaks the `Krillion #N` header pattern. The cog also runs an **archiver**: krillion.io only serves the *current* day's data publicly — past days sit behind the paid archive — so a daily task (plus a catch-up on startup) stores each day while it's live in the `puzzle_info` table; once today is stored with its answer sheet, later runs skip the fetch and only check for missed past days. It reads the day number and prompt texts from `/api/today`. Each day's answer sheet, from which it keeps each prompt's shrimp (100-point) and too smart (15-point, a rare smartass answer) answers, comes from the paid archive once the day is over: since December 2026 the site checks answers one at a time and no longer serves the current day's sheet publicly (the old `/api/reveal?date=<today>` route is gone), so answer sheets need `KRILLION_UNLOCK_TOKEN`. A prompt usually has a single star answer, so a 🌟 in someone's grid pins down the exact answer they gave; where a prompt has several, all are listed. The same goes for 🤡 too smart answers, which most prompts don't have at all. This powers the `/mystats` shrimp and too-smart catch lists and the leaderboard's best/worst-question fields. With `KRILLION_UNLOCK_TOKEN` set, each archive run also fills any past day that's missing (or was stored without its answer sheet) from the paid archive (`/api/archive/<day>` and `/api/archive/<day>/reveal`, token sent as the `x-krillion-unlock` header), so a day the bot was offline for isn't lost. Without the token, missed days stay missing. With `KRILLION_REFRESH_TOKEN` set, a second task snapshots the site's **Friends** tab four times a day — 15:00, 18:00, 21:00 and 23:45 US Eastern, so one failed fetch doesn't lose the day and only players finishing in the last 15 minutes are missed, plus one on startup, like the archiver's catch-up (`/api/friends`, authenticated as the bot owner via a Firebase ID token swapped from the refresh token). That tab shows today's scores of the owner's friends, plus the answers of friends who turned on answer sharing, once the owner has finished the daily; it only ever serves the current day, so each day's answers are stored in `krillion_friend_answers` as they appear. They're only ever shown for members who linked themselves with `/krillionlink`: in the daily post after the reset (midnight US Eastern), and to narrow down multi-answer prompts.
- **FoodGuessr** prefers a date embedded in the share text (e.g. `FoodGuessr - Thursday, Jun 18, 2026 UTC`) over the post date, and keeps only each player's best score per day.
- **Gauntle** also works out each run's **loading time**: the game shows it in its UI but not in the shared text, so it's the run's total minus the sum of the 11 effective game times (only for complete runs). It's computed when reading, so every past run has it with no re-parse. /mystats lists the player's lowest loading time after their category bests and adds it to the sum of bests; the team score adds the day's lowest loading time from anyone.
- **Gauntle** stores each category's raw solve time and its bonus/penalty adjustment (including the skip penalty) separately; rankings use the *effective* time (raw + adjustment), and the per-category table shows both — the effective time and the actual solve with its adjustment. The share text states the run's date without a year ("I ran the June 18th Gauntlet…"), so the bot infers it: it picks whichever year makes that date fall closest to the day the message was posted — which gets December/January boundary posts right. It also hooks live capture: a freshly posted run is compared against the poster's own history, and a new overall best and/or new category bests get a small reply (first-ever runs and first-time categories just set the baseline silently; history scans never replay old bests). A daily task (21:15 UTC, just after Gauntle's ~21:00 UTC reset) also posts the **team score** in every channel where Gauntle is tracked: for runs whose header date is that day, it takes each game's best effective time across all players and sums them. It only posts when at least two people played and catches up on the channel first; if the bot was offline at that moment, it posts the most recent missed one on startup.
- **Month-end auto-posting.** Each game cog's embed rendering lives in a `build_leaderboard` method that both the manual command and the auto-poster call, so an automatic post looks identical to a `/gauntle` run. A daily task (08:00 UTC by default; set `AUTOPOST_HOUR` to change) checks whether it's the 1st; if so it syncs and posts the just-finished month's board to every channel opted in via `/autopost` (stored in the `leaderboard_autopost` table). Every automatic post is recorded in `autopost_log`, so nothing is ever posted twice, and on startup the bot catches up on what it missed while off: yesterday's daily recap if the post time has passed, and last month's board if it's the 1st (after the post time), 2nd or 3rd. Only the most recent of each is caught up; a monthly board later than the 3rd is skipped. The same daily task also posts any game's daily recap (a cog's `build_daily_post`) — currently Krillion's previous-day friends' answers — to every channel opted in for that game.
- **`/mystats`** asks each game cog for its own `compare_stats` lines over everything cached for the channel — unique Catfishing solves, contested-day wins, average deltas, Gauntle personal bests with 👑 on channel records. For Catfishing it also fetches each unique solve's global solve rate from the catfishing.net API (stored per puzzle, see above) and lists the five hardest and five easiest answers nobody else in the channel got; if the API is unreachable the counts still work and only the lists are skipped. "Contested"/"shared" days mean at least two people posted, so playing alone never inflates a stat. The command only covers games whose leaderboard has been run in the channel at least once (it reuses their scan state for a cheap catch-up, never a surprise full scan).
- **Introductions** scans the full channel history rather than a month window. Resolving "invited by" text to an actual user uses a precedence chain: manual override (`/setinviter`) → an actual @mention in the intro → a taught alias (`/identify`) → a unique fuzzy match against member and intro names → otherwise flagged as unknown for `/whois`. The tree rendering prunes departed members' dead branches (keeping them only when a still-present member sits somewhere in their subtree) and splits oversized subtrees across multiple PNGs to stay within Discord's attachment limits. Its **activity numbers** come from Discord's message search (`GET /guilds/{id}/messages/search`): for each person drawn who's still in the server (people who've left get no numbers, aren't searched, and have their stored stats deleted when they leave and on the background check), one search by author gives their message count (`total_results`) and, from the newest hit, their last message date; a second with `has=image` counts their messages with images. Searches include age-restricted channels and only cover channels the bot can read. Search's real rate limit is tight (in practice about one search every few seconds) and isn't the one in Discord's response headers, so discord.py can't anticipate it. The bot therefore sends searches itself, one at a time, and adapts the gap between them: it starts at 3s, each 429 pauses all searches for Discord's `retry_after` and widens the gap by half (up to 10s), and every 10 successes in a row narrow it by a fifth (down to 0.5s). While Discord is still building a server's search index it answers 202 with a `retry_after`; the bot retries 5 times per search. At that pace a whole server takes longer than a command can wait (about 15 minutes for 90 people), so results are stored in `member_activity` and searched by a **background task**: `/invitemap` and `/invitecsv` wait up to 5 minutes for people with no stats yet, then draw with what's there (noting how many are still pending and roughly how long they'll take) while the search carries on. Stored stats count as current for a week: a run waits only for people with no stats yet (e.g. members who joined since) and refreshes anything older in the background without waiting, so after the first full pass both commands answer immediately. A background job also checks every 6 hours and refreshes stats over a week old, but only for servers that ran `/invitemap` or `/invitecsv` in the last month (recorded in `activity_usage`); for servers that haven't, it pauses until they do. The trade-off is that "days since last message" can be up to a week out of date. Each background run logs how many people it searched, how many 429s it hit and the gap it settled on. The score weighs a message with an image 3×, and is logarithmic relative to the most active person on the map (who gets 100), since message counts are heavily skewed toward a few people.

### Database (`database/`)

Storage is a single SQLite file, `database/database.db`, accessed through `aiosqlite` via the `DatabaseManager` wrapper in `database/__init__.py`. The schema (`database/schema.sql`) is applied with idempotent `CREATE TABLE IF NOT EXISTS` statements on every startup, so there is no migration step.

| Table | Purpose |
|---|---|
| `leaderboard_results` | One row per parsed result: game, channel, message, author, date played, and the JSON payload. Shared by all leaderboard cogs, namespaced by game. |
| `leaderboard_scan` | Per game+channel scan progress: newest message seen and how far back history has been covered. |
| `autopost_log` | Every automatic post that went out (game, channel, Krillion daily puzzle, Gauntle team-score date or month, message), so the schedule and the startup catch-up never repeat one. |
| `leaderboard_autopost` | Channels opted in to automatic month-end posts, per game (set by `/autopost`). |
| `puzzle_info` | Per-puzzle info fetched from a game's website, e.g. Krillion's daily prompt texts, shrimp answers and too smart answers (prompts archived on the day; answer sheets, and any missed days, filled from the paid archive once the day is over, when `KRILLION_UNLOCK_TOKEN` is set), and Catfishing's per-puzzle answer titles and global solve rates (re-fetched at 24 hours and 7 days old). Not rebuildable from Discord, though the Catfishing rows are re-fetched on demand if lost. |
| `krillion_links` | Discord member → krillion.io username, set by each member with `/krillionlink`. |
| `krillion_friend_answers` | Every Krillion friend's result per day, snapshotted from the owner's Friends tab (the site only serves the current day): their score, plus their answers if they share them (each round's answer and points; the prompt text is read from the day's `puzzle_info` archive, and a fetch whose rounds don't line up with the archived prompts isn't stored). Stored for all friends, but only shown for members who linked with `/krillionlink`, and private friends' rows have no answers. Not rebuildable. |
| `intro_channels` | Which channel holds each server's introductions. |
| `invite_aliases` | Name→user mappings taught via `/identify`. |
| `invite_overrides` | Per-member inviter pins set via `/setinviter`. |
| `member_activity` | Each invite-map member's message count, image-message count and last message date, from Discord's message search, with when it was fetched. A cache: refreshed in the background once a week old (while the server uses the map), and re-searched if lost. |
| `activity_usage` | When each server last ran `/invitemap` or `/invitecsv`; the weekly background refresh pauses for servers that haven't in a month. |

Everything in `leaderboard_results` and `leaderboard_scan` is a **cache** of what's in the Discord channels: `/rebuild` can wipe it at any time, and the next leaderboard command rebuilds it from message history.

The rest is **not** rebuildable — intro channel settings, taught aliases, inviter overrides, and autopost opt-ins are hand-curated state that only exists in this file. To protect it, the bot snapshots the database daily (04:00 UTC, with a catch-up on startup if today's is missing) into `database/backups/`, keeping the last 7 days. Snapshots use SQLite's online backup API, so they're safe to take while the bot is writing. The backups live inside the same `./database` volume mount as the database, so they survive container rebuilds; to restore one, stop the bot and copy it over `database/database.db`.
