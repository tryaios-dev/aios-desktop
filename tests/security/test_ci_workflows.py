"""Rules for the GitHub workflow files and the branch ruleset (supply chain, B-02).

- Every action is pinned to a full commit SHA, so a moved or hijacked tag cannot run in CI or in
  the release job (which holds the signing secrets). Dependabot keeps the pins current.
- Every job has a time limit, so a hung engine or model test cannot run for GitHub's six hours.
- Every check the ruleset requires (tools/github/main-ruleset.json) is a job CI really runs.
  A renamed job would otherwise leave a required check that never reports, and no pull request
  could merge.
- Every job a required job needs is required too: a skipped check counts as passed.
- nightly-alert waits for every other CI job, so any failed nightly run reaches it.
"""

import itertools
import json
import re
from pathlib import Path
from typing import Any

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
WORKFLOWS = sorted((ROOT / ".github" / "workflows").glob("*.yml"))
RULESET = ROOT / "tools" / "github" / "main-ruleset.json"
PINNED = re.compile(r"^[\w.-]+/[\w./-]+@[0-9a-f]{40}$")


def _load(path: Path) -> dict[str, Any]:
    data = yaml.safe_load(path.read_text("utf-8"))
    assert isinstance(data, dict), path.name
    return data


def _jobs(path: Path) -> dict[str, dict[str, Any]]:
    return _load(path)["jobs"]


def _triggers(path: Path) -> Any:
    data = _load(path)
    return data.get("on", data.get(True))  # YAML 1.1 reads the key `on` as True


def _uses(job: dict[str, Any]) -> list[str]:
    found = [job["uses"]] if "uses" in job else []  # a reusable workflow
    found += [step["uses"] for step in job.get("steps", []) if "uses" in step]
    return found


def check_contexts(job_id: str, job: dict[str, Any]) -> list[str]:
    """The check names GitHub shows for a job: its name, then its matrix values in brackets."""
    name = job.get("name", job_id)
    matrix = job.get("strategy", {}).get("matrix", {})
    axes = [v for k, v in matrix.items() if k not in ("include", "exclude") and isinstance(v, list)]
    if not axes:
        return [name]
    return [f"{name} ({', '.join(str(v) for v in combo)})" for combo in itertools.product(*axes)]


def test_there_are_workflows() -> None:
    assert WORKFLOWS


@pytest.mark.parametrize("path", WORKFLOWS, ids=lambda p: p.name)
def test_every_action_is_pinned_to_a_commit(path: Path) -> None:
    loose = [
        f"{job_id}: {uses}"
        for job_id, job in _jobs(path).items()
        for uses in _uses(job)
        if not uses.startswith(("./", "docker://")) and not PINNED.match(uses)
    ]
    assert not loose, f"pin these to a full commit SHA, with the version as a comment: {loose}"


@pytest.mark.parametrize("path", WORKFLOWS, ids=lambda p: p.name)
def test_every_job_has_a_time_limit(path: Path) -> None:
    missing = [job_id for job_id, job in _jobs(path).items() if "timeout-minutes" not in job]
    assert not missing, f"add timeout-minutes to: {missing}"


def _required() -> set[str]:
    ruleset = json.loads(RULESET.read_text("utf-8"))
    return {
        check["context"]
        for rule in ruleset["rules"]
        if rule["type"] == "required_status_checks"
        for check in rule["parameters"]["required_status_checks"]
    }


def test_every_job_a_required_job_needs_is_required_too() -> None:
    """When a needed job fails, the job that needs it is skipped, and GitHub counts a skipped
    required check as passed. So the needed job has to be required itself."""
    jobs = _jobs(ROOT / ".github" / "workflows" / "ci.yml")
    contexts = {job_id: set(check_contexts(job_id, job)) for job_id, job in jobs.items()}
    required = _required()
    missing = {
        context
        for job_id, job in jobs.items()
        if contexts[job_id] & required
        for needed in job.get("needs", [])
        for context in contexts[needed] - required
    }
    assert not missing, f"add to tools/github/main-ruleset.json: {sorted(missing)}"


def test_every_required_check_is_a_ci_job() -> None:
    required = _required()
    produced = {
        context
        for path in WORKFLOWS
        if "pull_request" in _triggers(path)
        for job_id, job in _jobs(path).items()
        for context in check_contexts(job_id, job)
    }
    never_reported = sorted(required - produced)
    assert not never_reported, (
        f"required by tools/github/main-ruleset.json but no pull-request job reports them: "
        f"{never_reported}. Rename them there too, then re-apply the ruleset "
        "(tools/github/apply-main-ruleset.ps1)."
    )


def test_nightly_alert_waits_for_every_ci_job() -> None:
    jobs = _jobs(ROOT / ".github" / "workflows" / "ci.yml")
    others = set(jobs) - {"nightly-alert"}
    assert set(jobs["nightly-alert"]["needs"]) == others


def test_check_contexts_follow_github_naming() -> None:
    job = {"strategy": {"matrix": {"os": ["ubuntu-latest", "windows-latest"]}}}
    assert check_contexts("py-unit", job) == ["py-unit (ubuntu-latest)", "py-unit (windows-latest)"]
    assert check_contexts("audit", {}) == ["audit"]
