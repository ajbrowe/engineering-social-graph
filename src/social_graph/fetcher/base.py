"""Common interface for VCS provider fetchers (GitHub, Bitbucket, ...)."""

from __future__ import annotations

from abc import ABC, abstractmethod
from datetime import datetime

from social_graph.models import PullRequest


class VCSFetcher(ABC):
    """Fetches pull requests with their review/comment interactions from a VCS provider."""

    @abstractmethod
    def fetch_repo_prs(
        self,
        repo_full_name: str,
        since: datetime | None = None,
        limit: int | None = None,
    ) -> list[PullRequest]:
        """Fetch merged/closed PRs for a repo, newest-updated first.

        Stops once a PR's updated_at falls at or before `since` (if given),
        or once `limit` PRs have been collected (if given).
        """
        raise NotImplementedError
