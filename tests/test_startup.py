"""Tests for waiting until Discord is reachable before the bot connects."""

import logging

import pytest

import startup


@pytest.fixture
def network(monkeypatch):
    """A scripted network: each entry is one check's result (True = reachable)."""
    state = {"results": [], "now": 0.0, "sleeps": 0}

    def reachable():
        ok = state["results"].pop(0) if state["results"] else True
        return None if ok else PermissionError(13, "Access is denied")

    def sleep(seconds):
        state["sleeps"] += 1
        state["now"] += seconds

    monkeypatch.setattr(startup, "_reachable", reachable)
    state["wait"] = lambda: startup.wait_for_discord(
        logging.getLogger("test"), sleep=sleep, clock=lambda: state["now"]
    )
    return state


def test_connects_straight_away_on_a_settled_network(network, caplog):
    with caplog.at_level(logging.INFO, logger="test"):
        assert network["wait"]() is True
    assert network["sleeps"] == startup.STABLE_CHECKS - 1
    assert caplog.text == ""


def test_waits_out_a_blocked_network(network, caplog):
    network["results"] = [False, False, True, True, True]
    with caplog.at_level(logging.INFO, logger="test"):
        assert network["wait"]() is True
    assert caplog.text.count("Can't reach Discord yet") == 2
    assert "Access is denied" in caplog.text
    assert "Discord is reachable again" in caplog.text


def test_a_flicker_of_connectivity_isnt_enough(network):
    # Up once, blocked again (like a VPN mid-reconnect), then settled.
    network["results"] = [True, False, True, True, True]
    assert network["wait"]() is True
    assert network["sleeps"] == 4  # needed three in a row after the blip


def test_gives_up_and_connects_anyway_after_the_limit(network, caplog):
    network["results"] = [False] * 1000
    with caplog.at_level(logging.INFO, logger="test"):
        assert network["wait"]() is False
    assert network["now"] >= startup.MAX_WAIT - startup.INTERVAL
    assert "connecting anyway" in caplog.text
