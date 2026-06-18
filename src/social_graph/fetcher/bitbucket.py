"""Bitbucket Cloud API client — fetches PRs and interactions over REST.

Bitbucket Cloud has no GraphQL API, so unlike GitHubFetcher this needs
one REST call per page of PRs, plus extra calls per PR for diffstat,
comments, and the activity feed (for review/approval events).
"""

from __future__ import annotations

from datetime import datetime, timezone

import requests as http_requests
from rich.console import Console

from social_graph.fetcher.base import VCSFetcher
from social_graph.models import Interaction, InteractionType, PullRequest, PullRequestState, User

console = Console()

BASE_URL = "https://api.bitbucket.org/2.0"


def _log(msg: str) -> None:
    console.print(msg)


def _parse_dt(s: str | None) -> datetime | None:
    if not s:
        return None
    dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


def _parse_author(actor: dict | None) -> User | None:
    if not actor:
        return None
    account_id = actor.get("account_id")
    login = actor.get("nickname") or actor.get("username") or "unknown"
    return User(
        id=account_id or login,
        login=login,
        name=actor.get("display_name"),
        avatar_url=(actor.get("links") or {}).get("avatar", {}).get("href"),
        html_url=(actor.get("links") or {}).get("html", {}).get("href"),
    )


class BitbucketFetcher(VCSFetcher):
    """Fetches PR data using Bitbucket Cloud's REST API."""

    def __init__(self, username: str, app_password: str) -> None:
        self._session = http_requests.Session()
        self._session.auth = (username, app_password)
        self._base_url = BASE_URL

    def fetch_repo_prs(
        self,
        repo_full_name: str,
        since: datetime | None = None,
        limit: int | None = None,
    ) -> list[PullRequest]:
        """Fetch merged/declined PRs, paginating via the `next` link until exhausted."""
        workspace, repo_slug = repo_full_name.split("/", 1)
        page_size = min(50, limit) if limit else 50

        url = f"{self._base_url}/repositories/{workspace}/{repo_slug}/pullrequests"
        params = {"state": ["MERGED", "DECLINED"], "sort": "-updated_on", "pagelen": page_size}

        all_prs: list[PullRequest] = []
        page = 0

        while url:
            page += 1
            _log(f"[cyan]Page {page}:[/cyan] Fetching up to {page_size} PRs...")

            resp = self._session.get(url, params=params)
            params = None  # the `next` URL already carries the query string

            if resp.status_code != 200:
                _log(f"[red]HTTP {resp.status_code}:[/red] {resp.text[:200]}")
                break

            data = resp.json()
            values = data.get("values", [])

            if page == 1:
                _log(f"  Total merged/declined PRs in repo: [cyan]{data.get('size', '?')}[/cyan]")

            if not values:
                break

            stopped_early = False
            for value in values:
                pr = self._parse_pr(value, repo_full_name)
                if not pr:
                    continue

                if since and pr.updated_at <= since:
                    _log(
                        f"  PR #{pr.number} updated {pr.updated_at.isoformat()} is at or before cutoff "
                        f"{since.isoformat()}, stopping."
                    )
                    stopped_early = True
                    break

                pr.additions, pr.deletions = self._fetch_diffstat(workspace, repo_slug, pr.number)
                pr.interactions = self._fetch_comments(workspace, repo_slug, pr.number)
                pr.interactions += self._fetch_reviews(workspace, repo_slug, pr.number)
                all_prs.append(pr)

            _log(f"  Got {len(values)} PRs this page [{len(all_prs)} total]")

            if stopped_early:
                break

            if limit and len(all_prs) >= limit:
                all_prs = all_prs[:limit]
                _log(f"  Reached limit of {limit} PRs.")
                break

            url = data.get("next")

        _log(f"Done. Fetched [green]{len(all_prs)}[/green] PRs.")
        return all_prs

    def _fetch_diffstat(self, workspace: str, repo_slug: str, pr_id: int) -> tuple[int, int]:
        """Sum added/removed lines across all changed files (diffstat is paginated per-file)."""
        url = f"{self._base_url}/repositories/{workspace}/{repo_slug}/pullrequests/{pr_id}/diffstat"
        additions = 0
        deletions = 0

        while url:
            resp = self._session.get(url)
            if resp.status_code != 200:
                _log(f"[red]HTTP {resp.status_code}[/red] fetching diffstat for PR #{pr_id}: {resp.text[:200]}")
                break

            data = resp.json()
            for entry in data.get("values", []):
                additions += entry.get("lines_added", 0) or 0
                deletions += entry.get("lines_removed", 0) or 0

            url = data.get("next")

        return additions, deletions

    def _fetch_comments(self, workspace: str, repo_slug: str, pr_id: int) -> list[Interaction]:
        """Fetch PR comments, splitting inline code comments from general discussion comments.

        Bitbucket returns both kinds from the same paginated endpoint; a comment
        is an inline review comment if it has an `inline` field, otherwise it's
        a general issue-style comment.
        """
        url = f"{self._base_url}/repositories/{workspace}/{repo_slug}/pullrequests/{pr_id}/comments"
        interactions: list[Interaction] = []

        while url:
            resp = self._session.get(url)
            if resp.status_code != 200:
                _log(f"[red]HTTP {resp.status_code}[/red] fetching comments for PR #{pr_id}: {resp.text[:200]}")
                break

            data = resp.json()
            for entry in data.get("values", []):
                if entry.get("deleted"):
                    continue
                user = _parse_author(entry.get("user"))
                if not user:
                    continue
                comment_type = InteractionType.REVIEW_COMMENT if entry.get("inline") else InteractionType.ISSUE_COMMENT
                interactions.append(Interaction(
                    user=user,
                    type=comment_type,
                    created_at=_parse_dt(entry.get("created_on")) or datetime.now(timezone.utc),
                ))

            url = data.get("next")

        return interactions

    def _fetch_reviews(self, workspace: str, repo_slug: str, pr_id: int) -> list[Interaction]:
        """Derive REVIEW interactions from the PR activity feed.

        Bitbucket has no first-class review object like GitHub's GraphQL
        `reviews`; approvals and change requests only show up as events in
        the (paginated) activity feed.
        """
        url = f"{self._base_url}/repositories/{workspace}/{repo_slug}/pullrequests/{pr_id}/activity"
        interactions: list[Interaction] = []

        while url:
            resp = self._session.get(url)
            if resp.status_code != 200:
                _log(f"[red]HTTP {resp.status_code}[/red] fetching activity for PR #{pr_id}: {resp.text[:200]}")
                break

            data = resp.json()
            for entry in data.get("values", []):
                review_event = entry.get("approval") or entry.get("changes_requested")
                if not review_event:
                    continue
                user = _parse_author(review_event.get("user"))
                if not user:
                    continue
                interactions.append(Interaction(
                    user=user,
                    type=InteractionType.REVIEW,
                    created_at=_parse_dt(review_event.get("date")) or datetime.now(timezone.utc),
                ))

            url = data.get("next")

        return interactions

    def _parse_pr(self, value: dict, repo_full_name: str) -> PullRequest | None:
        author = _parse_author(value.get("author"))
        if not author:
            return None

        updated_at = _parse_dt(value.get("updated_on")) or datetime.now(timezone.utc)
        state = PullRequestState.MERGED if value.get("state") == "MERGED" else PullRequestState.CLOSED
        # Bitbucket's PR object has no merged_on field, so approximate it with
        # updated_on — accurate in practice since merging is the last update to a PR.

        return PullRequest(
            number=value["id"],
            repo=repo_full_name,
            author=author,
            state=state,
            created_at=_parse_dt(value.get("created_on")) or datetime.now(timezone.utc),
            updated_at=updated_at,
            merged_at=updated_at if state == PullRequestState.MERGED else None,
        )
