"""Tests for BitbucketFetcher PR listing and pagination."""

from datetime import datetime, timezone
from unittest.mock import MagicMock, patch

from social_graph.fetcher.base import VCSFetcher
from social_graph.fetcher.bitbucket import BitbucketFetcher
from social_graph.models import PullRequestState


def _pr_value(pr_id: int, updated_on: str, state: str = "MERGED", login: str = "alice") -> dict:
    return {
        "id": pr_id,
        "state": state,
        "created_on": "2026-01-01T00:00:00.000000+00:00",
        "updated_on": updated_on,
        "author": {
            "account_id": f"acct-{login}",
            "nickname": login,
            "display_name": login.capitalize(),
            "links": {"avatar": {"href": f"https://avatar/{login}"}, "html": {"href": f"https://bb/{login}"}},
        },
    }


def _response(values: list[dict], next_url: str | None = None, size: int | None = None) -> MagicMock:
    resp = MagicMock()
    resp.status_code = 200
    resp.json.return_value = {"values": values, "next": next_url, "size": size if size is not None else len(values)}
    return resp


def test_bitbucket_fetcher_is_a_vcs_fetcher():
    assert issubclass(BitbucketFetcher, VCSFetcher)
    assert isinstance(BitbucketFetcher(username="u", app_password="p"), VCSFetcher)


def test_fetch_repo_prs_parses_single_page():
    fetcher = BitbucketFetcher(username="u", app_password="p")
    page = _response([_pr_value(1, "2026-06-01T00:00:00.000000+00:00")])

    with patch.object(fetcher._session, "get", return_value=page) as mock_get:
        prs = fetcher.fetch_repo_prs("acme/widgets")

    assert mock_get.call_count == 1
    assert len(prs) == 1
    pr = prs[0]
    assert pr.number == 1
    assert pr.repo == "acme/widgets"
    assert pr.author.login == "alice"
    assert pr.author.name == "Alice"
    assert pr.state == PullRequestState.MERGED
    assert pr.merged_at == pr.updated_at
    assert pr.interactions == []
    assert pr.additions == 0 and pr.deletions == 0


def test_fetch_repo_prs_follows_next_link():
    fetcher = BitbucketFetcher(username="u", app_password="p")
    page1 = _response(
        [_pr_value(2, "2026-06-02T00:00:00.000000+00:00")],
        next_url="https://api.bitbucket.org/2.0/repositories/acme/widgets/pullrequests?page=2",
    )
    page2 = _response([_pr_value(1, "2026-06-01T00:00:00.000000+00:00")])

    with patch.object(fetcher._session, "get", side_effect=[page1, page2]) as mock_get:
        prs = fetcher.fetch_repo_prs("acme/widgets")

    assert mock_get.call_count == 2
    assert [pr.number for pr in prs] == [2, 1]
    # second call hits the `next` URL directly, with no extra params
    assert mock_get.call_args_list[1].kwargs["params"] is None


def test_fetch_repo_prs_stops_at_since_cutoff():
    fetcher = BitbucketFetcher(username="u", app_password="p")
    page = _response(
        [
            _pr_value(3, "2026-06-03T00:00:00.000000+00:00"),
            _pr_value(2, "2026-06-01T00:00:00.000000+00:00"),
        ]
    )
    since = datetime(2026, 6, 2, tzinfo=timezone.utc)

    with patch.object(fetcher._session, "get", return_value=page):
        prs = fetcher.fetch_repo_prs("acme/widgets", since=since)

    assert [pr.number for pr in prs] == [3]


def test_fetch_repo_prs_respects_limit():
    fetcher = BitbucketFetcher(username="u", app_password="p")
    page = _response(
        [
            _pr_value(3, "2026-06-03T00:00:00.000000+00:00"),
            _pr_value(2, "2026-06-02T00:00:00.000000+00:00"),
        ]
    )

    with patch.object(fetcher._session, "get", return_value=page):
        prs = fetcher.fetch_repo_prs("acme/widgets", limit=1)

    assert [pr.number for pr in prs] == [3]


def test_fetch_repo_prs_declined_state_maps_to_closed():
    fetcher = BitbucketFetcher(username="u", app_password="p")
    page = _response([_pr_value(1, "2026-06-01T00:00:00.000000+00:00", state="DECLINED")])

    with patch.object(fetcher._session, "get", return_value=page):
        prs = fetcher.fetch_repo_prs("acme/widgets")

    assert prs[0].state == PullRequestState.CLOSED
    assert prs[0].merged_at is None
