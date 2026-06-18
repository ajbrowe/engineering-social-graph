"""Tests that run_build selects the GitHub or Bitbucket fetcher based on `provider`."""

from datetime import datetime, timezone
from unittest.mock import patch

from social_graph.builder import run_build
from social_graph.config import Config
from social_graph.models import PullRequest, PullRequestState, User


def _fake_pr() -> PullRequest:
    now = datetime.now(timezone.utc)
    return PullRequest(
        number=1,
        repo="acme/widgets",
        author=User(id="1", login="alice"),
        state=PullRequestState.MERGED,
        created_at=now,
        updated_at=now,
        merged_at=now,
    )


def _run(tmp_path, provider, monkeypatch):
    config = Config(
        github_token="ghtoken",
        bitbucket_username="bbuser",
        bitbucket_app_password="bbpass",
        cache_dir=tmp_path,
    )
    monkeypatch.setattr("social_graph.output.visualization.compute_lines_from_git", lambda *a, **k: {})
    monkeypatch.setattr("social_graph.graph.code_expertise.detect_areas", lambda *a, **k: [])
    run_build(
        config=config,
        org="acme",
        repos=["widgets"],
        repo_path=str(tmp_path),
        provider=provider,
        log=lambda msg: None,
    )


def test_run_build_uses_github_fetcher_by_default(tmp_path, monkeypatch):
    with patch("social_graph.fetcher.github.GitHubFetcher") as mock_github, patch(
        "social_graph.fetcher.bitbucket.BitbucketFetcher"
    ) as mock_bitbucket:
        mock_github.return_value.fetch_repo_prs.return_value = [_fake_pr()]
        _run(tmp_path, "github", monkeypatch)

    mock_github.assert_called_once_with("ghtoken")
    mock_bitbucket.assert_not_called()


def test_run_build_uses_bitbucket_fetcher_when_provider_is_bitbucket(tmp_path, monkeypatch):
    with patch("social_graph.fetcher.github.GitHubFetcher") as mock_github, patch(
        "social_graph.fetcher.bitbucket.BitbucketFetcher"
    ) as mock_bitbucket:
        mock_bitbucket.return_value.fetch_repo_prs.return_value = [_fake_pr()]
        _run(tmp_path, "bitbucket", monkeypatch)

    mock_bitbucket.assert_called_once_with("bbuser", "bbpass")
    mock_github.assert_not_called()
