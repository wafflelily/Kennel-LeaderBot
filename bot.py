"""
Copyright © Krypton 2019-Present - https://github.com/kkrypt0nn (https://krypton.ninja)
Description:
🐍 A simple template to start to code your own and personalized Discord bot in Python

Version: 6.5.0
"""

import logging
import os
import platform
import random
import sys
from logging.handlers import RotatingFileHandler

import aiosqlite
import discord
from discord.ext import commands, tasks
from discord.ext.commands import Context
from dotenv import load_dotenv

from database import DatabaseManager
from startup import wait_for_discord

load_dotenv()

"""	
Setup bot intents (events restrictions)
For more information about intents, please go to the following websites:
https://discordpy.readthedocs.io/en/latest/intents.html
https://discordpy.readthedocs.io/en/latest/intents.html#privileged-intents


Default Intents:
intents.bans = True
intents.dm_messages = True
intents.dm_reactions = True
intents.dm_typing = True
intents.emojis = True
intents.emojis_and_stickers = True
intents.guild_messages = True
intents.guild_reactions = True
intents.guild_scheduled_events = True
intents.guild_typing = True
intents.guilds = True
intents.integrations = True
intents.invites = True
intents.messages = True # `message_content` is required to get the content of the messages
intents.reactions = True
intents.typing = True
intents.voice_states = True
intents.webhooks = True

Privileged Intents (Needs to be enabled on developer portal of Discord), please use them only if you need them:
intents.members = True
intents.message_content = True
intents.presences = True
"""

intents = discord.Intents.default()

# Required so the bot can read message text when scanning channel history
# (e.g. the /foodguessr leaderboard command). This is a privileged intent and
# must also be enabled in the Discord developer portal under Bot > Privileged
# Gateway Intents.
intents.message_content = True

# Populates and keeps the guild member cache current, so the leaderboard cogs
# can resolve each player's up-to-date server nickname from their stored id
# without hitting the API on every command (see leaderboard.base._resolve_names).
# This is also a privileged intent and must be enabled in the Discord developer
# portal under Bot > Privileged Gateway Intents ("Server Members Intent").
intents.members = True

"""
Uncomment this if you want to use prefix (normal) commands.
It is recommended to use slash commands and therefore not use prefix commands.

If you want to use prefix commands, make sure to also enable the intent below in the Discord developer portal.
"""
# intents.message_content = True

# Setup both of the loggers


class LoggingFormatter(logging.Formatter):
    # Colors
    black = "\x1b[30m"
    red = "\x1b[31m"
    green = "\x1b[32m"
    yellow = "\x1b[33m"
    blue = "\x1b[34m"
    gray = "\x1b[38m"
    # Styles
    reset = "\x1b[0m"
    bold = "\x1b[1m"

    COLORS = {
        logging.DEBUG: gray + bold,
        logging.INFO: blue + bold,
        logging.WARNING: yellow + bold,
        logging.ERROR: red,
        logging.CRITICAL: red + bold,
    }

    def format(self, record):
        log_color = self.COLORS[record.levelno]
        format = "(black){asctime}(reset) (levelcolor){levelname:<8}(reset) (green){name}(reset) {message}"
        format = format.replace("(black)", self.black + self.bold)
        format = format.replace("(reset)", self.reset)
        format = format.replace("(levelcolor)", log_color)
        format = format.replace("(green)", self.green + self.bold)
        formatter = logging.Formatter(format, "%Y-%m-%d %H:%M:%S", style="{")
        return formatter.format(record)


def _prepare_console() -> bool:
    """
    Let the console show coloured log lines; returns whether it can.

    The classic Windows console (e.g. the window the startup script opens)
    only understands colour codes once a program switches them on, and shows
    them as junk like "←[1m" otherwise, so they're switched on here. If that
    isn't possible, or anywhere output isn't a real terminal (a redirected
    file or pipe), the log is written without colour codes.
    """
    if os.name != "nt":
        return hasattr(sys.stderr, "isatty") and sys.stderr.isatty()
    import ctypes

    kernel32 = ctypes.windll.kernel32
    colours = True
    for std_handle in (-11, -12):  # stdout, stderr (where the log goes)
        handle = kernel32.GetStdHandle(std_handle)
        mode = ctypes.c_uint32()
        if not kernel32.GetConsoleMode(handle, ctypes.byref(mode)):
            colours = False  # not a console (redirected), so no colour codes
            continue
        enable_vt = 0x0004  # ENABLE_VIRTUAL_TERMINAL_PROCESSING
        if not kernel32.SetConsoleMode(handle, mode.value | enable_vt):
            colours = False
    return colours


logger = logging.getLogger("discord_bot")
logger.setLevel(logging.INFO)

# Console handler: coloured where the console supports it, plain otherwise.
console_handler = logging.StreamHandler()
console_handler.setFormatter(
    LoggingFormatter()
    if _prepare_console()
    else logging.Formatter(
        "{asctime} {levelname:<8} {name} {message}", "%Y-%m-%d %H:%M:%S", style="{"
    )
)
# File handler — rotated so history survives restarts without growing unbounded.
_logs_dir = os.path.join(os.path.realpath(os.path.dirname(__file__)), "logs")
os.makedirs(_logs_dir, exist_ok=True)
file_handler = RotatingFileHandler(
    filename=os.path.join(_logs_dir, "discord.log"),
    encoding="utf-8",
    maxBytes=5 * 1024 * 1024,
    backupCount=3,
)
file_handler_formatter = logging.Formatter(
    "[{asctime}] [{levelname:<8}] {name}: {message}", "%Y-%m-%d %H:%M:%S", style="{"
)
file_handler.setFormatter(file_handler_formatter)

# Add the handlers
logger.addHandler(console_handler)
logger.addHandler(file_handler)


class DiscordBot(commands.Bot):
    def __init__(self) -> None:
        super().__init__(
            command_prefix=commands.when_mentioned_or(os.getenv("PREFIX")),
            intents=intents,
            help_command=None,
        )
        """
        This creates custom bot variables so that we can access these variables in cogs more easily.

        For example, The logger is available using the following code:
        - self.logger # In this class
        - bot.logger # In this file
        - self.bot.logger # In cogs
        """
        self.logger = logger
        self.database = None
        self.bot_prefix = os.getenv("PREFIX")
        self.invite_link = os.getenv("INVITE_LINK")
        # Shown by /botinfo; override with the OWNER_NAME env var.
        self.owner_name = os.getenv("OWNER_NAME", "batterysnek")
        # Bot version, maintained in the VERSION file (the minor is bumped
        # automatically by the bump-version workflow on every push to main;
        # bump the major by editing the file).
        try:
            with open(
                f"{os.path.realpath(os.path.dirname(__file__))}/VERSION",
                encoding="utf-8",
            ) as file:
                self.version = file.read().strip() or "unknown"
        except OSError:
            self.version = "unknown"
        # Rotating "Playing ..." statuses; override with a comma-separated
        # STATUSES env var.
        self.statuses = [
            status.strip()
            for status in os.getenv("STATUSES", "").split(",")
            if status.strip()
        ] or [
            "Battery is so cool",
            "mmm, food",
            "le catfishing",
            "🐟🐟🐟🐟🐟 hehe fish",
            "🥚 close enough counts",
            "reading Wikipedia categories for fun",
            '"1987 births"',
            "10/10 cats or I log off",
            "one cat. ONE. 🐈",
            "avec l'cooby :3",
            "girlfriend buff OP",
            "wowie zowie mamma mia",
            "oughhhhh",
            "one day the answer WILL be ayahuasca",
            "it's twinning friday",
            "Small Catfishing Humiliation",
            "fire reacting a 1/10 🔥",
            "cheating at catfishing (being french)",
            "in my lanternfish era 🏮",
            "⬛ it's dark down here",
            "if in doubt: Republic of the Congo",
            "civ 5 came in clutch again",
            "early cat gets the fish",
            "headmate diff",
            "tfw sistercucked",
            "all my homies hate clambers",
            "♪ mine diamonds ♪",
            "playing yoursweeper",
            "help me budget this my sub-10 is dying",
            "goodbye shapeup",
            "ratiole is always 50:50)",
            "misclicking minesweeper",
        ]
        # Statuses still to show this round; refilled with a fresh shuffle
        # once empty, so every status gets a turn before any repeats.
        self._status_queue: list[str] = []

    async def init_db(self) -> None:
        async with aiosqlite.connect(
            f"{os.path.realpath(os.path.dirname(__file__))}/database/database.db"
        ) as db:
            with open(
                f"{os.path.realpath(os.path.dirname(__file__))}/database/schema.sql",
                encoding = "utf-8"
            ) as file:
                await db.executescript(file.read())
            await db.commit()

    async def load_cogs(self) -> None:
        """
        The code in this function is executed whenever the bot will start.
        """
        for file in os.listdir(f"{os.path.realpath(os.path.dirname(__file__))}/cogs"):
            if file.endswith(".py"):
                extension = file[:-3]
                try:
                    await self.load_extension(f"cogs.{extension}")
                    self.logger.info(f"Loaded extension '{extension}'")
                except Exception as e:
                    exception = f"{type(e).__name__}: {e}"
                    self.logger.error(
                        f"Failed to load extension {extension}\n{exception}"
                    )

    @tasks.loop(minutes=10.0)
    async def status_task(self) -> None:
        """
        Setup the game status task of the bot.
        """
        if not self._status_queue:
            self._status_queue = random.sample(self.statuses, len(self.statuses))
        await self.change_presence(
            activity=discord.Game(self._status_queue.pop())
        )

    @status_task.before_loop
    async def before_status_task(self) -> None:
        """
        Before starting the status changing task, we make sure the bot is ready
        """
        await self.wait_until_ready()

    async def setup_hook(self) -> None:
        """
        This will just be executed when the bot starts the first time.
        """
        self.logger.info(f"Logged in as {self.user.name}")
        self.logger.info(f"Bot version: {self.version}")
        self.logger.info(f"discord.py API version: {discord.__version__}")
        self.logger.info(f"Python version: {platform.python_version()}")
        self.logger.info(
            f"Running on: {platform.system()} {platform.release()} ({os.name})"
        )
        self.logger.info("-------------------")
        await self.init_db()
        await self.load_cogs()
        self.status_task.start()
        self.database = DatabaseManager(
            connection=await aiosqlite.connect(
                f"{os.path.realpath(os.path.dirname(__file__))}/database/database.db"
            )
        )

    async def close(self) -> None:
        """
        Shut down, closing the database too. Its connection runs a background
        thread that keeps Python alive until it's closed, so without this a
        crash (e.g. a failed connection to Discord) leaves the process hung
        instead of exiting, and the startup script never restarts it.
        """
        try:
            await super().close()
        finally:
            if self.database is not None:
                connection, self.database = self.database.connection, None
                await connection.close()

    async def on_message(self, message: discord.Message) -> None:
        """
        The code in this event is executed every time someone sends a message, with or without the prefix

        :param message: The message that was sent.
        """
        if message.author == self.user or message.author.bot:
            return
        await self.process_commands(message)

    async def on_command_completion(self, context: Context) -> None:
        """
        The code in this event is executed every time a normal command has been *successfully* executed.

        :param context: The context of the command that has been executed.
        """
        full_command_name = context.command.qualified_name
        split = full_command_name.split(" ")
        executed_command = str(split[0])
        if context.guild is not None:
            self.logger.info(
                f"Executed {executed_command} command in {context.guild.name} (ID: {context.guild.id}) by {context.author} (ID: {context.author.id})"
            )
        else:
            self.logger.info(
                f"Executed {executed_command} command by {context.author} (ID: {context.author.id}) in DMs"
            )

    async def on_command_error(self, context: Context, error) -> None:
        """
        The code in this event is executed every time a normal valid command catches an error.

        :param context: The context of the normal command that failed executing.
        :param error: The error that has been faced.
        """
        if isinstance(error, commands.CommandOnCooldown):
            minutes, seconds = divmod(error.retry_after, 60)
            hours, minutes = divmod(minutes, 60)
            hours = hours % 24
            embed = discord.Embed(
                description=f"**Please slow down** - You can use this command again in {f'{round(hours)} hours' if round(hours) > 0 else ''} {f'{round(minutes)} minutes' if round(minutes) > 0 else ''} {f'{round(seconds)} seconds' if round(seconds) > 0 else ''}.",
                color=0xE02B2B,
            )
            await context.send(embed=embed)
        elif isinstance(error, commands.NotOwner):
            embed = discord.Embed(
                description="You are not the owner of the bot!", color=0xE02B2B
            )
            await context.send(embed=embed)
            if context.guild:
                self.logger.warning(
                    f"{context.author} (ID: {context.author.id}) tried to execute an owner only command in the guild {context.guild.name} (ID: {context.guild.id}), but the user is not an owner of the bot."
                )
            else:
                self.logger.warning(
                    f"{context.author} (ID: {context.author.id}) tried to execute an owner only command in the bot's DMs, but the user is not an owner of the bot."
                )
        elif isinstance(error, commands.MissingPermissions):
            embed = discord.Embed(
                description="You are missing the permission(s) `"
                + ", ".join(error.missing_permissions)
                + "` to execute this command!",
                color=0xE02B2B,
            )
            await context.send(embed=embed)
        elif isinstance(error, commands.BotMissingPermissions):
            embed = discord.Embed(
                description="I am missing the permission(s) `"
                + ", ".join(error.missing_permissions)
                + "` to fully perform this command!",
                color=0xE02B2B,
            )
            await context.send(embed=embed)
        elif isinstance(error, commands.MissingRequiredArgument):
            embed = discord.Embed(
                title="Error!",
                # We need to capitalize because the command arguments have no capital letter in the code and they are the first word in the error message.
                description=str(error).capitalize(),
                color=0xE02B2B,
            )
            await context.send(embed=embed)
        else:
            # Anything unexpected: log the traceback and tell the user, so a
            # deferred slash command doesn't hang on "thinking..." forever.
            original = getattr(error, "original", error)
            command_name = (
                context.command.qualified_name if context.command else "unknown"
            )
            self.logger.error(
                f"Unhandled exception in the {command_name} command:",
                exc_info=original,
            )
            embed = discord.Embed(
                title="Error!",
                description=(
                    "Something went wrong while running that command. "
                    "The error has been logged."
                ),
                color=0xE02B2B,
            )
            try:
                await context.send(embed=embed)
            except discord.HTTPException:
                pass  # interaction expired or channel unwritable; already logged


# Guarded so importing this module can never start the bot by accident.
if __name__ == "__main__":
    for required in ("TOKEN", "PREFIX"):
        if not os.getenv(required):
            raise SystemExit(
                f"The {required} environment variable is not set - "
                "add it to your .env file (see the README)."
            )

    # Right after the PC starts or wakes (e.g. while a VPN reconnects), Discord
    # can be unreachable for a while; connecting then crashes the bot.
    wait_for_discord(logger)
    bot = DiscordBot()
    bot.run(os.getenv("TOKEN"))
