"""Spot a stalled lattice-log heavy CI dispatcher.

The heavy phase (pytest and Cypress) runs one run at a time on Talos. A CI run asks
for it with its `request-heavy` job; a dispatcher then starts a `CI heavy` run for it.
If the dispatcher misses a tick, Talos sits idle while that request waits. Between
Dec 12 and Dec 14, 8 of 18 handoffs stalled for 78 to 513 minutes (healthy ones took
0 to 6), and nothing showed it.

A request counts as stalled when all of these hold:
  - its `request-heavy` job succeeded at least HEAVY_STALL_MINUTES ago, within the
    last 12 hours
  - it is the newest request on its branch (an older one was replaced by a newer commit)
  - its CI run was not cancelled
  - no `CI heavy` run was started for it
  - nothing heavy is running: no active `CI heavy` job and no busy non-light runner,
    so a run that is just waiting its turn behind a long one is not reported

Known limit: a branch deleted after its run asked can show as waiting until the
12-hour lookback ends.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta

from django.conf import settings
from django.utils import timezone

from monitor.models import GitHubRunner, RunnerJob
from monitor.services.runner_jobs import STALE_AFTER, format_seconds

REQUEST_JOB = "request-heavy"
HEAVY_WORKFLOW = "CI heavy"
LOOKBACK = timedelta(hours=12)
ERROR_AFTER = timedelta(hours=1)
ACTIVE_STATUSES = ("queued", "in_progress")
LIGHT_LABEL = "light"


@dataclass(frozen=True)
class HeavyStall:
    run_id: int
    branch: str
    pr_number: int | None
    waiting_seconds: float
    html_url: str


def stall_threshold() -> timedelta:
    return timedelta(minutes=settings.HEAVY_STALL_MINUTES)


def talos_is_busy(now: datetime) -> bool:
    """True when a heavy job is active or a non-light runner is busy."""
    heavy_active = RunnerJob.objects.filter(
        workflow_name=HEAVY_WORKFLOW,
        status__in=ACTIVE_STATUSES,
        completed_at__isnull=True,
        updated_at__gte=now - STALE_AFTER,
    ).exists()
    if heavy_active:
        return True
    return any(
        LIGHT_LABEL not in (runner.labels or [])
        for runner in GitHubRunner.objects.filter(busy=True)
    )


def heavy_stalls(
    *, now: datetime | None = None, threshold: timedelta | None = None
) -> list[HeavyStall]:
    """Requests that have waited past the threshold while Talos was idle."""
    now = now or timezone.now()
    threshold = threshold or stall_threshold()
    if talos_is_busy(now):
        return []

    requests = RunnerJob.objects.filter(
        job_name=REQUEST_JOB,
        conclusion="success",
        completed_at__gte=now - LOOKBACK,
    ).order_by("completed_at")
    newest: dict[str, RunnerJob] = {}
    for job in requests:
        newest[job.head_branch] = job

    served = set(
        RunnerJob.objects.filter(
            workflow_name=HEAVY_WORKFLOW, origin_run_id__isnull=False
        ).values_list("origin_run_id", flat=True)
    )

    stalls = []
    for job in newest.values():
        waited = now - job.completed_at
        if waited < threshold:
            continue
        if job.run_conclusion == "cancelled" or job.run_id in served:
            continue
        stalls.append(
            HeavyStall(
                run_id=job.run_id,
                branch=job.head_branch,
                pr_number=job.pr_number,
                waiting_seconds=waited.total_seconds(),
                html_url=job.html_url,
            )
        )
    stalls.sort(key=lambda stall: -stall.waiting_seconds)
    return stalls


def heavy_stall_items(*, now: datetime | None = None) -> list[dict[str, str]]:
    """Dashboard attention items (same shape as dashboard.attention_items)."""
    stalls = heavy_stalls(now=now)
    if not stalls:
        return []
    oldest = stalls[0]
    level = "error" if oldest.waiting_seconds >= ERROR_AFTER.total_seconds() else "warn"
    target = f"PR #{oldest.pr_number}" if oldest.pr_number else oldest.branch
    count = len(stalls)
    plural = "" if count == 1 else "s"
    return [
        {
            "level": level,
            "text": (
                f"Heavy CI idle: {count} run{plural} waiting for Talos, oldest "
                f"{format_seconds(oldest.waiting_seconds)} ({target}). "
                "The dispatcher may have stalled."
            ),
        }
    ]
