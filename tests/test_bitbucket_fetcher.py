"""Tests for BitbucketFetcher PR listing, pagination, and diffstat."""

from datetime import datetime, timezone
from unittest.mock import MagicMock, patch

from social_graph.fetcher.base import VCSFetcher
from social_graph.fetcher.bitbucket import BitbucketFetcher
from social_graph.models import InteractionType, PullRequestState

PR_LIST_URL = "https://api.bitbucket.org/2.0/repositories/acme/widgets/pullrequests"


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


def _response(json_body: dict) -> MagicMock:
    resp = MagicMock()
    resp.status_code = 200
    resp.json.return_value = json_body
    return resp


def _pr_list_page(values: list[dict], next_url: str | None = None, size: int | None = None) -> dict:
    return {"values": values, "next": next_url, "size": size if size is not None else len(values)}


def _diffstat_page(entries: list[dict], next_url: str | None = None) -> dict:
    return {"values": entries, "next": next_url}


def _diffstat_url(pr_id: int) -> str:
    return f"{PR_LIST_URL}/{pr_id}/diffstat"


def _comments_url(pr_id: int) -> str:
    return f"{PR_LIST_URL}/{pr_id}/comments"


def _comments_page(entries: list[dict], next_url: str | None = None) -> dict:
    return {"values": entries, "next": next_url}


def _comment_value(login: str, created_on: str, inline: dict | None = None, deleted: bool = False) -> dict:
    value = {
        "created_on": created_on,
        "deleted": deleted,
        "user": {
            "account_id": f"acct-{login}",
            "nickname": login,
            "display_name": login.capitalize(),
        },
    }
    if inline is not None:
        value["inline"] = inline
    return value


def _activity_url(pr_id: int) -> str:
    return f"{PR_LIST_URL}/{pr_id}/activity"


def _activity_page(entries: list[dict], next_url: str | None = None) -> dict:
    return {"values": entries, "next": next_url}


def _approval_value(login: str, date: str) -> dict:
    return {"approval": {"date": date, "user": {
        "account_id": f"acct-{login}", "nickname": login, "display_name": login.capitalize(),
    }}}


def _changes_requested_value(login: str, date: str) -> dict:
    return {"changes_requested": {"date": date, "user": {
        "account_id": f"acct-{login}", "nickname": login, "display_name": login.capitalize(),
    }}}


def _router(routes: dict[str, MagicMock | list[MagicMock]]):
    """Build a `Session.get(url, ...)` side_effect that dispatches by URL.

    `routes` values can be a single response (returned every time) or a list
    of responses consumed in order (for paginated endpoints). Any diffstat,
    comments, or activity URL not given an explicit route defaults to an
    empty page, so tests that aren't exercising those endpoints don't need
    to stub them.
    """
    calls: dict[str, int] = {}

    def _get(url, **kwargs):
        if url not in routes and ("/diffstat" in url or "/comments" in url or "/activity" in url):
            return _response(_diffstat_page([]))
        route = routes[url]
        if isinstance(route, list):
            idx = calls.get(url, 0)
            calls[url] = idx + 1
            return route[idx]
        return route

    return _get


def test_bitbucket_fetcher_is_a_vcs_fetcher():
    assert issubclass(BitbucketFetcher, VCSFetcher)
    assert isinstance(BitbucketFetcher(username="u", app_password="p"), VCSFetcher)


def test_fetch_repo_prs_parses_single_page_with_diffstat():
    fetcher = BitbucketFetcher(username="u", app_password="p")
    routes = {
        PR_LIST_URL: _response(_pr_list_page([_pr_value(1, "2026-06-01T00:00:00.000000+00:00")])),
        _diffstat_url(1): _response(_diffstat_page([{"lines_added": 10, "lines_removed": 3}])),
    }

    with patch.object(fetcher._session, "get", side_effect=_router(routes)):
        prs = fetcher.fetch_repo_prs("acme/widgets")

    assert len(prs) == 1
    pr = prs[0]
    assert pr.number == 1
    assert pr.repo == "acme/widgets"
    assert pr.author.login == "alice"
    assert pr.author.name == "Alice"
    assert pr.state == PullRequestState.MERGED
    assert pr.merged_at == pr.updated_at
    assert pr.interactions == []
    assert pr.additions == 10
    assert pr.deletions == 3


def test_fetch_repo_prs_follows_next_link():
    fetcher = BitbucketFetcher(username="u", app_password="p")
    next_page_url = PR_LIST_URL + "?page=2"
    routes = {
        PR_LIST_URL: _response(
            _pr_list_page([_pr_value(2, "2026-06-02T00:00:00.000000+00:00")], next_url=next_page_url)
        ),
        next_page_url: _response(_pr_list_page([_pr_value(1, "2026-06-01T00:00:00.000000+00:00")])),
        _diffstat_url(2): _response(_diffstat_page([])),
        _diffstat_url(1): _response(_diffstat_page([])),
    }

    with patch.object(fetcher._session, "get", side_effect=_router(routes)) as mock_get:
        prs = fetcher.fetch_repo_prs("acme/widgets")

    assert [pr.number for pr in prs] == [2, 1]
    # the call to the `next` URL carries no extra params (it already has the query string)
    next_page_calls = [c for c in mock_get.call_args_list if c.args[0] == next_page_url]
    assert next_page_calls[0].kwargs["params"] is None


def test_fetch_repo_prs_stops_at_since_cutoff():
    fetcher = BitbucketFetcher(username="u", app_password="p")
    routes = {
        PR_LIST_URL: _response(
            _pr_list_page(
                [
                    _pr_value(3, "2026-06-03T00:00:00.000000+00:00"),
                    _pr_value(2, "2026-06-01T00:00:00.000000+00:00"),
                ]
            )
        ),
        _diffstat_url(3): _response(_diffstat_page([])),
    }
    since = datetime(2026, 6, 2, tzinfo=timezone.utc)

    with patch.object(fetcher._session, "get", side_effect=_router(routes)):
        prs = fetcher.fetch_repo_prs("acme/widgets", since=since)

    assert [pr.number for pr in prs] == [3]


def test_fetch_repo_prs_respects_limit():
    fetcher = BitbucketFetcher(username="u", app_password="p")
    routes = {
        PR_LIST_URL: _response(
            _pr_list_page(
                [
                    _pr_value(3, "2026-06-03T00:00:00.000000+00:00"),
                    _pr_value(2, "2026-06-02T00:00:00.000000+00:00"),
                ]
            )
        ),
        _diffstat_url(3): _response(_diffstat_page([])),
        _diffstat_url(2): _response(_diffstat_page([])),
    }

    with patch.object(fetcher._session, "get", side_effect=_router(routes)):
        prs = fetcher.fetch_repo_prs("acme/widgets", limit=1)

    assert [pr.number for pr in prs] == [3]


def test_fetch_repo_prs_declined_state_maps_to_closed():
    fetcher = BitbucketFetcher(username="u", app_password="p")
    routes = {
        PR_LIST_URL: _response(_pr_list_page([_pr_value(1, "2026-06-01T00:00:00.000000+00:00", state="DECLINED")])),
        _diffstat_url(1): _response(_diffstat_page([])),
    }

    with patch.object(fetcher._session, "get", side_effect=_router(routes)):
        prs = fetcher.fetch_repo_prs("acme/widgets")

    assert prs[0].state == PullRequestState.CLOSED
    assert prs[0].merged_at is None


def test_fetch_repo_prs_splits_inline_and_issue_comments():
    fetcher = BitbucketFetcher(username="u", app_password="p")
    routes = {
        PR_LIST_URL: _response(_pr_list_page([_pr_value(1, "2026-06-01T00:00:00.000000+00:00")])),
        _comments_url(1): _response(
            _comments_page([
                _comment_value("bob", "2026-06-01T01:00:00.000000+00:00", inline={"path": "a.py"}),
                _comment_value("carol", "2026-06-01T02:00:00.000000+00:00"),
            ])
        ),
    }

    with patch.object(fetcher._session, "get", side_effect=_router(routes)):
        prs = fetcher.fetch_repo_prs("acme/widgets")

    interactions = prs[0].interactions
    assert len(interactions) == 2
    by_login = {i.user.login: i.type for i in interactions}
    assert by_login["bob"] == InteractionType.REVIEW_COMMENT
    assert by_login["carol"] == InteractionType.ISSUE_COMMENT


def test_fetch_comments_skips_deleted_and_follows_pagination():
    fetcher = BitbucketFetcher(username="u", app_password="p")
    next_comments_url = _comments_url(1) + "?page=2"
    routes = {
        _comments_url(1): _response(
            _comments_page(
                [
                    _comment_value("bob", "2026-06-01T01:00:00.000000+00:00"),
                    _comment_value("dave", "2026-06-01T01:30:00.000000+00:00", deleted=True),
                ],
                next_url=next_comments_url,
            )
        ),
        next_comments_url: _response(
            _comments_page([_comment_value("carol", "2026-06-01T02:00:00.000000+00:00")])
        ),
    }

    with patch.object(fetcher._session, "get", side_effect=_router(routes)):
        interactions = fetcher._fetch_comments("acme", "widgets", 1)

    assert [i.user.login for i in interactions] == ["bob", "carol"]
    assert all(i.type == InteractionType.ISSUE_COMMENT for i in interactions)


def test_fetch_repo_prs_includes_reviews_from_activity_feed():
    fetcher = BitbucketFetcher(username="u", app_password="p")
    routes = {
        PR_LIST_URL: _response(_pr_list_page([_pr_value(1, "2026-06-01T00:00:00.000000+00:00")])),
        _activity_url(1): _response(
            _activity_page([
                _approval_value("bob", "2026-06-01T01:00:00.000000+00:00"),
                _changes_requested_value("carol", "2026-06-01T02:00:00.000000+00:00"),
                {"update": {"date": "2026-06-01T00:30:00.000000+00:00"}},
            ])
        ),
    }

    with patch.object(fetcher._session, "get", side_effect=_router(routes)):
        prs = fetcher.fetch_repo_prs("acme/widgets")

    reviews = [i for i in prs[0].interactions if i.type == InteractionType.REVIEW]
    assert {i.user.login for i in reviews} == {"bob", "carol"}


def test_fetch_reviews_follows_pagination_and_ignores_non_review_events():
    fetcher = BitbucketFetcher(username="u", app_password="p")
    next_activity_url = _activity_url(1) + "?page=2"
    routes = {
        _activity_url(1): _response(
            _activity_page(
                [
                    _approval_value("bob", "2026-06-01T01:00:00.000000+00:00"),
                    {"comment": {"id": 1}},
                ],
                next_url=next_activity_url,
            )
        ),
        next_activity_url: _response(
            _activity_page([_changes_requested_value("carol", "2026-06-01T02:00:00.000000+00:00")])
        ),
    }

    with patch.object(fetcher._session, "get", side_effect=_router(routes)):
        interactions = fetcher._fetch_reviews("acme", "widgets", 1)

    assert [i.user.login for i in interactions] == ["bob", "carol"]
    assert all(i.type == InteractionType.REVIEW for i in interactions)


def test_fetch_diffstat_sums_multiple_files_and_pages():
    fetcher = BitbucketFetcher(username="u", app_password="p")
    next_diffstat_url = _diffstat_url(1) + "?page=2"
    routes = {
        _diffstat_url(1): _response(
            _diffstat_page([{"lines_added": 5, "lines_removed": 1}], next_url=next_diffstat_url)
        ),
        next_diffstat_url: _response(_diffstat_page([{"lines_added": 2, "lines_removed": 7}])),
    }

    with patch.object(fetcher._session, "get", side_effect=_router(routes)):
        additions, deletions = fetcher._fetch_diffstat("acme", "widgets", 1)

    assert additions == 7
    assert deletions == 8
