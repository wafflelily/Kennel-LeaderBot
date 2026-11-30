"""
Wait for a working connection to Discord before the bot connects.

Right after the PC starts or wakes, the network can refuse connections for a
while — e.g. a VPN with a kill switch blocks apps ("Access is denied") until
its tunnel is up. Connecting then makes discord.py crash on its first
connection, so the bot first checks it can reach Discord's gateway, and only
goes ahead once that has worked a few times in a row, i.e. the network has
settled rather than flickered on for a moment.
"""

import socket
import time

GATEWAY = ("gateway.discord.gg", 443)
# How long one connection attempt may take, and the gap between attempts.
ATTEMPT_TIMEOUT = 5
INTERVAL = 5
# Successes in a row that count as settled (about 10 seconds apart).
STABLE_CHECKS = 3
# Give up waiting after this long and connect anyway (a crash then just means
# the startup script restarts the bot).
MAX_WAIT = 300


def _reachable() -> OSError | None:
    """Try one connection to the gateway; None if it worked, else the error."""
    try:
        with socket.create_connection(GATEWAY, timeout=ATTEMPT_TIMEOUT):
            return None
    except OSError as error:
        return error


def wait_for_discord(logger, *, sleep=time.sleep, clock=time.monotonic) -> bool:
    """
    Block until Discord's gateway has been reachable ``STABLE_CHECKS`` times
    in a row, logging while it isn't. Returns False if it gave up after
    ``MAX_WAIT`` seconds.
    """
    start = clock()
    in_a_row = 0
    waited = False
    while True:
        error = _reachable()
        if error is None:
            in_a_row += 1
            if in_a_row >= STABLE_CHECKS:
                if waited:
                    logger.info("Discord is reachable again; connecting")
                return True
        else:
            in_a_row = 0
            waited = True
            logger.warning(f"Can't reach Discord yet ({error}); waiting for the network")
        if clock() - start >= MAX_WAIT:
            logger.warning(
                f"Discord still isn't reliably reachable after {MAX_WAIT}s; "
                "connecting anyway"
            )
            return False
        sleep(INTERVAL)
