"""Measures real latency of the metrics pipeline against a seeded, realistic-sized dataset.

Not a test - a one-off measurement script to produce honest numbers for the README/resume,
run manually against buildboard_test:

    DATABASE_URL=postgresql://postgres:postgres@localhost:5432/buildboard_test \
    REDIS_URL=redis://localhost:6379 \
    python scripts/benchmark_metrics.py
"""

import os
import random
import statistics
import time
import uuid
from datetime import datetime, timedelta

os.environ.setdefault("DATABASE_URL", "postgresql://postgres:postgres@localhost:5432/buildboard_test")
os.environ.setdefault("REDIS_URL", "redis://localhost:6379")

from sqlalchemy import text

from app.core.security import verify_github_signature
from app.database import SessionLocal
from app.models import Repo, WorkflowRun
from app.services.metrics_service import calculate_health_score, detect_flaky_builds

N_REPOS = 5
RUNS_PER_REPO = 2_000
BENCHMARK_ITERATIONS = 200


def seed(db) -> list[uuid.UUID]:
    db.execute(text("TRUNCATE TABLE workflow_runs, repos RESTART IDENTITY CASCADE"))
    db.commit()

    repo_ids = []
    for i in range(N_REPOS):
        repo = Repo(owner="bench", name=f"repo-{i}", full_name=f"bench/repo-{i}", webhook_secret="s")
        db.add(repo)
        db.flush()
        repo_ids.append(repo.id)

    branches = ["main", "develop", "feature/x", "feature/y"]
    now = datetime.utcnow()

    runs = []
    for repo_id in repo_ids:
        # A pool of commits that occasionally repeat per (branch, sha) so detect_flaky_builds
        # has real flaky pairs to find, not just N distinct rows to scan.
        commit_pool = [uuid.uuid4().hex[:12] for _ in range(RUNS_PER_REPO // 3)]
        for _ in range(RUNS_PER_REPO):
            completed_at = now - timedelta(days=random.uniform(0, 60))
            conclusion = random.choices(["success", "failure", "cancelled"], weights=[0.82, 0.15, 0.03])[0]
            runs.append(
                {
                    "id": uuid.uuid4(),
                    "repo_id": repo_id,
                    "github_run_id": random.randint(1, 2**31),
                    "workflow_name": "CI",
                    "branch": random.choice(branches),
                    "commit_sha": random.choice(commit_pool),
                    "status": "completed",
                    "conclusion": conclusion,
                    "started_at": completed_at - timedelta(seconds=random.randint(20, 900)),
                    "completed_at": completed_at,
                    "duration_seconds": random.randint(20, 900),
                }
            )
    db.bulk_insert_mappings(WorkflowRun, runs)
    db.commit()
    return repo_ids


def percentile(samples: list[float], pct: float) -> float:
    return statistics.quantiles(samples, n=100)[pct - 1]


def time_calls(fn, iterations: int) -> list[float]:
    samples = []
    for _ in range(iterations):
        start = time.perf_counter()
        fn()
        samples.append((time.perf_counter() - start) * 1000)  # ms
    return samples


def main():
    db = SessionLocal()
    print(
        f"Seeding {N_REPOS} repos x {RUNS_PER_REPO} runs = {N_REPOS * RUNS_PER_REPO} total workflow_runs..."
    )
    repo_ids = seed(db)
    print("Seed complete.\n")

    for label, fn in [
        ("calculate_health_score", lambda rid=repo_ids[0]: calculate_health_score(db, rid, days=30)),
        ("detect_flaky_builds", lambda rid=repo_ids[0]: detect_flaky_builds(db, rid, days=30)),
    ]:
        samples = time_calls(fn, BENCHMARK_ITERATIONS)
        print(
            f"{label}: n={BENCHMARK_ITERATIONS} runs against {RUNS_PER_REPO}-row repo | "
            f"p50={percentile(samples, 50):.2f}ms  p95={percentile(samples, 95):.2f}ms  "
            f"max={max(samples):.2f}ms"
        )

    # Signature verification is pure CPU (no DB), so it gets far more iterations.
    payload = b'{"action": "completed", "workflow_run": {"id": 123456789}}' * 20  # realistic-ish payload size
    secret = "benchmark-secret"
    import hashlib
    import hmac as hmac_mod

    digest = hmac_mod.new(key=secret.encode(), msg=payload, digestmod=hashlib.sha256).hexdigest()
    signature = f"sha256={digest}"

    sig_samples = time_calls(lambda: verify_github_signature(payload, signature, secret), 10_000)
    print(
        f"verify_github_signature: n=10000 | "
        f"p50={percentile(sig_samples, 50) * 1000:.1f}us  p95={percentile(sig_samples, 95) * 1000:.1f}us"
    )

    db.execute(text("TRUNCATE TABLE workflow_runs, repos RESTART IDENTITY CASCADE"))
    db.commit()
    db.close()


if __name__ == "__main__":
    main()
