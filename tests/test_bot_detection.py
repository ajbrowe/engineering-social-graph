"""Tests for bot/service-account detection."""

import pytest

from social_graph.models import User


@pytest.mark.parametrize(
    "login",
    [
        "dependabot[bot]",
        "renovate[bot]",
        "github-actions[bot]",
        "bitbucket-pipelines",
        "pipelines",
        "renovate-bot",
    ],
)
def test_known_bot_logins_are_detected(login):
    user = User(id="1", login=login)
    assert user.is_bot_or_service


def test_human_login_is_not_detected_as_bot():
    user = User(id="1", login="alice")
    assert not user.is_bot_or_service


def test_is_bot_flag_overrides_login_heuristic():
    user = User(id="1", login="alice", is_bot=True)
    assert user.is_bot_or_service
