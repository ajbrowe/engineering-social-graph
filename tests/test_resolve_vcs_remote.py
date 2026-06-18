"""Tests for VCS remote URL parsing (GitHub and Bitbucket)."""

from unittest.mock import MagicMock, patch

import pytest

from social_graph.config import resolve_vcs_remote


def _mock_remote(url: str) -> MagicMock:
    result = MagicMock()
    result.returncode = 0
    result.stdout = url + "\n"
    return result


@pytest.mark.parametrize(
    "url,expected",
    [
        ("git@github.com:acme/widgets.git", ("github", "acme", "widgets")),
        ("https://github.com/acme/widgets.git", ("github", "acme", "widgets")),
        ("https://github.com/acme/widgets", ("github", "acme", "widgets")),
        ("https://user@github.com/acme/widgets.git", ("github", "acme", "widgets")),
        ("git@bitbucket.org:acme/widgets.git", ("bitbucket", "acme", "widgets")),
        ("https://bitbucket.org/acme/widgets.git", ("bitbucket", "acme", "widgets")),
        ("https://user@bitbucket.org/acme/widgets.git", ("bitbucket", "acme", "widgets")),
    ],
)
def test_resolve_vcs_remote_parses_known_providers(url, expected):
    with patch("social_graph.config.subprocess.run", return_value=_mock_remote(url)):
        assert resolve_vcs_remote("/some/repo") == expected


def test_resolve_vcs_remote_unknown_host_raises():
    with patch("social_graph.config.subprocess.run", return_value=_mock_remote("git@gitlab.com:acme/widgets.git")):
        with pytest.raises(ValueError):
            resolve_vcs_remote("/some/repo")


def test_resolve_vcs_remote_no_origin_raises():
    result = MagicMock()
    result.returncode = 1
    with patch("social_graph.config.subprocess.run", return_value=result):
        with pytest.raises(ValueError):
            resolve_vcs_remote("/some/repo")
