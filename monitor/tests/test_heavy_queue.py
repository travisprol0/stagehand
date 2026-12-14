from datetime import timedelta

import pytest
from django.utils import timezone

from monitor.collectors.github import _origin_run_id, _store_job
from monitor.models import GitHubRunner, Host, RunnerJob, RunnerStatus
from monitor.services.dashboard import attention_items
from monitor.services.heavy_queue import heavy_stall_items, heavy_stalls

SHA = "a" * 40
_ids = iter(range(5000, 90000))


@pytest.fixture
def talos(db):
    return Host.objects.create(name="talos", hostname="talos.local")


def request_job(
    *,
    ago_minutes,
    run_id,
    branch="issue/1-x",
    pr=7,
    conclusion="success",
    run_conclusion="success",
):
    return RunnerJob.objects.create(
        github_job_id=next(_ids),
        run_id=run_id,
        repository="travisprol0/lattice-log",
        workflow_name="CI",
        job_name="request-heavy",
        head_branch=branch,
        pr_number=pr,
        html_url=f"https://example.test/runs/{run_id}",
        status="completed",
        conclusion=conclusion,
        run_conclusion=run_conclusion,
        runner_name="talos-light",
        completed_at=timezone.now() - timedelta(minutes=ago_minutes),
    )


def heavy_job(*, origin, status="completed", active=False):
    return RunnerJob.objects.create(
        github_job_id=next(_ids),
        run_id=origin + 1000,
        repository="travisprol0/lattice-log",
        workflow_name="CI heavy",
        job_name="plan",
        status=status,
        origin_run_id=origin,
        completed_at=None if active else timezone.now(),
    )


def test_a_request_waiting_past_the_threshold_with_talos_idle_is_a_stall(talos):
    request_job(ago_minutes=40, run_id=1)
    [stall] = heavy_stalls()
    assert stall.run_id == 1
    assert stall.branch == "issue/1-x"
    assert stall.pr_number == 7
    assert 39 * 60 < stall.waiting_seconds < 41 * 60


def test_a_request_younger_than_the_threshold_is_not_a_stall(talos):
    request_job(ago_minutes=5, run_id=1)
    assert heavy_stalls() == []


def test_a_served_request_is_not_a_stall(talos):
    request_job(ago_minutes=40, run_id=1)
    heavy_job(origin=1)
    assert heavy_stalls() == []


def test_a_cancelled_run_or_failed_request_is_not_a_stall(talos):
    request_job(ago_minutes=40, run_id=1, run_conclusion="cancelled")
    request_job(ago_minutes=40, run_id=2, branch="issue/2-y", conclusion="skipped")
    assert heavy_stalls() == []


def test_only_the_newest_request_on_a_branch_counts(talos):
    request_job(ago_minutes=90, run_id=1)
    request_job(ago_minutes=3, run_id=2)
    assert heavy_stalls() == []
    request_job(ago_minutes=60, run_id=3, branch="issue/9-z")
    request_job(ago_minutes=30, run_id=4, branch="issue/9-z")
    [stall] = heavy_stalls()
    assert stall.run_id == 4


def test_a_request_older_than_the_lookback_is_ignored(talos):
    request_job(ago_minutes=13 * 60, run_id=1)
    assert heavy_stalls() == []


def test_nothing_is_a_stall_while_a_heavy_job_is_active(talos):
    request_job(ago_minutes=40, run_id=1)
    heavy_job(origin=99, status="in_progress", active=True)
    assert heavy_stalls() == []


def test_nothing_is_a_stall_while_a_non_light_runner_is_busy(talos):
    request_job(ago_minutes=40, run_id=1)
    GitHubRunner.objects.create(
        host=talos,
        runner_id=1,
        name="talos-1",
        labels=["self-hosted", "talos"],
        status=RunnerStatus.ACTIVE,
        busy=True,
    )
    assert heavy_stalls() == []


def test_a_busy_light_runner_does_not_hide_a_stall(talos):
    request_job(ago_minutes=40, run_id=1)
    GitHubRunner.objects.create(
        host=talos,
        runner_id=2,
        name="talos-light",
        labels=["self-hosted", "light"],
        status=RunnerStatus.ACTIVE,
        busy=True,
    )
    assert len(heavy_stalls()) == 1


def test_the_stall_text_names_the_wait_and_turns_to_error_after_an_hour(talos):
    request_job(ago_minutes=40, run_id=1)
    [item] = heavy_stall_items()
    assert item["level"] == "warn"
    assert "Heavy CI idle: 1 run waiting for Talos" in item["text"]
    assert "PR #7" in item["text"]
    request_job(ago_minutes=75, run_id=2, branch="issue/2-y", pr=None)
    [item] = heavy_stall_items()
    assert item["level"] == "error"
    assert "2 runs waiting" in item["text"]
    assert "issue/2-y" in item["text"]


def test_attention_items_show_the_stall_on_the_local_host_only(talos, settings):
    settings.HOST_NAME = "talos"
    hermes = Host.objects.create(name="hermes", hostname="hermes.local")
    request_job(ago_minutes=40, run_id=1)
    assert any("Heavy CI idle" in item["text"] for item in attention_items(talos))
    assert not any("Heavy CI idle" in item["text"] for item in attention_items(hermes))


def test_origin_run_id_is_read_from_the_heavy_run_title():
    title = f"heavy issue/1-x {SHA} origin 4242"
    assert _origin_run_id({"display_title": title}) == 4242
    assert _origin_run_id({"display_title": "CI"}) is None
    assert _origin_run_id({}) is None


def test_store_job_records_the_run_conclusion_and_origin(talos):
    run = {
        "id": 77,
        "name": "CI heavy",
        "conclusion": "success",
        "display_title": f"heavy issue/1-x {SHA} origin 4242",
        "head_branch": "issue/1-x",
    }
    job = {
        "id": 123,
        "run_id": 77,
        "name": "plan",
        "status": "completed",
        "conclusion": "success",
        "runner_name": "talos-light",
        "runner_id": 9,
    }
    _store_job(job, "travisprol0/lattice-log", run, [talos])
    stored = RunnerJob.objects.get(github_job_id=123)
    assert stored.run_conclusion == "success"
    assert stored.origin_run_id == 4242
