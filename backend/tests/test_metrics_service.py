import uuid
from datetime import datetime, timedelta

from app.models import Repo, WorkflowRun
from app.services.metrics_service import calculate_health_score, calculate_pass_rate, detect_flaky_builds


def _make_repo(db) -> uuid.UUID:
    repo = Repo(
        owner="octocat",
        name="hello-world",
        full_name=f"octocat/hello-world-{uuid.uuid4()}",
        webhook_secret="s",
    )
    db.add(repo)
    db.commit()
    db.refresh(repo)
    return repo.id


def _make_run(
    db,
    repo_id,
    *,
    branch="main",
    commit_sha="abc123",
    conclusion="success",
    duration_seconds=60,
    completed_at=None,
):
    run = WorkflowRun(
        id=uuid.uuid4(),
        repo_id=repo_id,
        github_run_id=uuid.uuid4().int % (2**31),
        workflow_name="CI",
        branch=branch,
        commit_sha=commit_sha,
        status="completed",
        conclusion=conclusion,
        started_at=(completed_at or datetime.utcnow()) - timedelta(seconds=duration_seconds),
        completed_at=completed_at or datetime.utcnow(),
        duration_seconds=duration_seconds,
    )
    db.add(run)
    db.commit()
    return run


# ---- calculate_pass_rate ----


def test_pass_rate_with_no_runs_returns_none_not_zero(db):
    repo_id = _make_repo(db)
    result = calculate_pass_rate(db, repo_id)
    # None means "no data yet" - must stay distinguishable from "0% pass rate".
    assert result["pass_rate"] is None
    assert result["total_runs"] == 0


def test_pass_rate_excludes_cancelled_and_skipped_from_denominator(db):
    repo_id = _make_repo(db)
    _make_run(db, repo_id, conclusion="success")
    _make_run(db, repo_id, conclusion="failure")
    _make_run(db, repo_id, conclusion="cancelled")
    _make_run(db, repo_id, conclusion="skipped")

    result = calculate_pass_rate(db, repo_id)

    assert result["total_runs"] == 2
    assert result["pass_rate"] == 50.0


def test_pass_rate_only_counts_runs_within_window(db):
    repo_id = _make_repo(db)
    _make_run(db, repo_id, conclusion="success", completed_at=datetime.utcnow() - timedelta(days=1))
    _make_run(db, repo_id, conclusion="failure", completed_at=datetime.utcnow() - timedelta(days=60))

    result = calculate_pass_rate(db, repo_id, days=30)

    assert result["total_runs"] == 1
    assert result["pass_rate"] == 100.0


# ---- calculate_health_score ----


def test_health_score_equals_pass_rate_when_no_duration_slowdown(db):
    repo_id = _make_repo(db)
    for _ in range(8):
        _make_run(db, repo_id, conclusion="success", duration_seconds=60)
    for _ in range(2):
        _make_run(db, repo_id, conclusion="failure", duration_seconds=60)

    result = calculate_health_score(db, repo_id)

    assert result["pass_rate"] == 80.0
    assert result["health_score"] == 80.0


def test_health_score_penalty_caps_at_20_points_even_for_huge_slowdown(db):
    repo_id = _make_repo(db)
    now = datetime.utcnow()
    # Previous 30-60 day window: fast builds.
    for _ in range(5):
        _make_run(
            db, repo_id, conclusion="success", duration_seconds=30, completed_at=now - timedelta(days=45)
        )
    # Current 0-30 day window: same pass rate, but 10x slower - and all successful, so
    # pass rate stays 100% and only the duration trend can move the score.
    for _ in range(5):
        _make_run(
            db, repo_id, conclusion="success", duration_seconds=300, completed_at=now - timedelta(days=1)
        )

    result = calculate_health_score(db, repo_id, days=30)

    # Pass rate is 100; an uncapped penalty for a 10x slowdown would be ~900 points.
    # It must clamp to 20, leaving health_score at exactly 80.
    assert result["pass_rate"] == 100.0
    assert result["health_score"] == 80.0


def test_health_score_handles_moderate_uncapped_slowdown(db):
    # Regression test: a slowdown small enough to stay UNDER the 20-point cap means
    # duration_penalty is min()'d down to the raw Postgres AVG() result, which psycopg2
    # returns as decimal.Decimal - if that Decimal isn't cast to float before reaching
    # `pass_rate - duration_penalty`, this raises TypeError. A slowdown large enough to hit
    # the 20.0 cap doesn't exercise this path, since the float literal 20.0 wins the min()
    # instead - which is exactly why the huge-slowdown test above didn't catch it.
    repo_id = _make_repo(db)
    now = datetime.utcnow()
    for _ in range(5):
        _make_run(
            db, repo_id, conclusion="success", duration_seconds=100, completed_at=now - timedelta(days=45)
        )
    for _ in range(5):
        _make_run(
            db, repo_id, conclusion="success", duration_seconds=105, completed_at=now - timedelta(days=1)
        )

    result = calculate_health_score(db, repo_id, days=30)

    assert result["health_score"] is not None
    assert 0.0 <= result["health_score"] <= 100.0


def test_health_score_never_goes_negative(db):
    repo_id = _make_repo(db)
    now = datetime.utcnow()
    for _ in range(10):
        _make_run(
            db, repo_id, conclusion="success", duration_seconds=30, completed_at=now - timedelta(days=45)
        )
    # Low pass rate AND a slowdown - penalty could in principle push score below 0.
    for _ in range(1):
        _make_run(
            db, repo_id, conclusion="success", duration_seconds=300, completed_at=now - timedelta(days=1)
        )
    for _ in range(9):
        _make_run(
            db, repo_id, conclusion="failure", duration_seconds=300, completed_at=now - timedelta(days=1)
        )

    result = calculate_health_score(db, repo_id, days=30)

    assert result["health_score"] >= 0.0


# ---- detect_flaky_builds ----


def test_flags_same_commit_with_both_success_and_failure(db):
    repo_id = _make_repo(db)
    _make_run(db, repo_id, branch="main", commit_sha="deadbeef", conclusion="success")
    _make_run(db, repo_id, branch="main", commit_sha="deadbeef", conclusion="failure")

    result = detect_flaky_builds(db, repo_id)

    assert result["flaky_count"] == 1
    assert result["flaky_commits"][0]["commit_sha"] == "deadbeef"


def test_does_not_flag_consistently_passing_commit(db):
    repo_id = _make_repo(db)
    _make_run(db, repo_id, branch="main", commit_sha="c1", conclusion="success")
    _make_run(db, repo_id, branch="main", commit_sha="c1", conclusion="success")

    result = detect_flaky_builds(db, repo_id)

    assert result["flaky_count"] == 0


def test_does_not_flag_two_different_commits_each_run_once(db):
    repo_id = _make_repo(db)
    _make_run(db, repo_id, branch="main", commit_sha="c1", conclusion="success")
    _make_run(db, repo_id, branch="main", commit_sha="c2", conclusion="failure")

    result = detect_flaky_builds(db, repo_id)

    assert result["flaky_count"] == 0


def test_same_commit_on_different_branches_not_flagged_together(db):
    # Cherry-picks/backports can put one commit sha on two branches with different outcomes -
    # that's not flakiness, so the grouping key must be (branch, sha), not sha alone.
    repo_id = _make_repo(db)
    _make_run(db, repo_id, branch="main", commit_sha="shared-sha", conclusion="success")
    _make_run(db, repo_id, branch="release", commit_sha="shared-sha", conclusion="failure")

    result = detect_flaky_builds(db, repo_id)

    assert result["flaky_count"] == 0
