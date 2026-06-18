"""Tests for the VCSFetcher provider interface."""

import inspect

import pytest

from social_graph.fetcher.base import VCSFetcher
from social_graph.fetcher.github import GitHubFetcher


def test_vcs_fetcher_cannot_be_instantiated_directly():
    with pytest.raises(TypeError):
        VCSFetcher()


def test_github_fetcher_is_a_vcs_fetcher():
    assert issubclass(GitHubFetcher, VCSFetcher)
    assert isinstance(GitHubFetcher(token="x"), VCSFetcher)


def test_github_fetcher_fetch_repo_prs_matches_interface_signature():
    base_sig = inspect.signature(VCSFetcher.fetch_repo_prs)
    impl_sig = inspect.signature(GitHubFetcher.fetch_repo_prs)
    assert list(base_sig.parameters) == list(impl_sig.parameters)
