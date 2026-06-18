"""Tests for credential resolution (env var → keychain fallback)."""

from unittest.mock import patch

from social_graph.config import (
    _resolve_bitbucket_app_password,
    _resolve_bitbucket_username,
    _resolve_github_token,
)


def test_resolve_github_token_prefers_env_var(monkeypatch):
    monkeypatch.setenv("GITHUB_TOKEN", "from-env")
    assert _resolve_github_token() == "from-env"


def test_resolve_github_token_falls_back_to_keychain(monkeypatch):
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    with patch("social_graph.config.subprocess.run", side_effect=FileNotFoundError):
        with patch("social_graph.config.secrets_get", return_value="from-keychain") as mock_get:
            assert _resolve_github_token() == "from-keychain"
            mock_get.assert_called_once_with("GITHUB_TOKEN")


def test_resolve_bitbucket_username_prefers_env_var(monkeypatch):
    monkeypatch.setenv("BITBUCKET_USERNAME", "jdoe")
    assert _resolve_bitbucket_username() == "jdoe"


def test_resolve_bitbucket_username_falls_back_to_keychain(monkeypatch):
    monkeypatch.delenv("BITBUCKET_USERNAME", raising=False)
    with patch("social_graph.config.secrets_get", return_value="jdoe-from-keychain") as mock_get:
        assert _resolve_bitbucket_username() == "jdoe-from-keychain"
        mock_get.assert_called_once_with("BITBUCKET_USERNAME")


def test_resolve_bitbucket_app_password_prefers_env_var(monkeypatch):
    monkeypatch.setenv("BITBUCKET_APP_PASSWORD", "secret-from-env")
    assert _resolve_bitbucket_app_password() == "secret-from-env"


def test_resolve_bitbucket_app_password_falls_back_to_keychain(monkeypatch):
    monkeypatch.delenv("BITBUCKET_APP_PASSWORD", raising=False)
    with patch("social_graph.config.secrets_get", return_value="secret-from-keychain") as mock_get:
        assert _resolve_bitbucket_app_password() == "secret-from-keychain"
        mock_get.assert_called_once_with("BITBUCKET_APP_PASSWORD")
