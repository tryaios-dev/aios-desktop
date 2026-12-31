"""Rules for the GitHub workflow files and the branch ruleset (supply chain, B-02).

- Every action is pinned to a full commit SHA, so a moved or hijacked tag cannot run in CI or in
  the release job (which holds the signing secrets). That includes the actions used by our own
  composite actions (.github/actions). Dependabot keeps the pins current.
- Every job has a time limit, so a hung engine or model test cannot run for GitHub's six hours.
  A job that calls a reusable workflow cannot have one (GitHub refuses it): the jobs it calls do.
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
ACTIONS = sorted((ROOT / ".github" / "actions").rglob("action.y*ml"))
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
    """What a job, or the ``runs`` part of a composite action, uses."""
    found = [job["uses"]] if "uses" in job else []  # a reusable workflow
    found += [step["uses"] for step in job.get("steps", []) if "uses" in step]
    return found


def _loose(uses: list[str]) -> list[str]:
    return [u for u in uses if not u.startswith(("./", "docker://")) and not PINNED.match(u)]


# A called job that runs only when the caller sets a boolean input, or only when it does not.
_INPUT_IF = re.compile(r"^(?:\$\{\{\s*)?(!?)\s*inputs\.(\w+)(?:\s*\}\})?$")


def _runs_for(inner_job: dict[str, Any], given: dict[str, Any]) -> bool:
    """False for a called job the caller switches off (``if: inputs.one_job`` without it)."""
    m = _INPUT_IF.match(str(inner_job.get("if", "")).strip())
    if not m:
        return True
    return bool(given.get(m.group(2), False)) != (m.group(1) == "!")


def check_contexts(job_id: str, job: dict[str, Any]) -> list[str]:
    """The check names GitHub shows for a job: its name, then its matrix values in brackets. A job
    that calls a reusable workflow shows each called job it runs as "<caller> / <called job>". A
    part written as an expression (``${{ matrix.engine }}``) can be any text there."""
    name = job.get("name", job_id)
    called = job.get("uses", "")
    if called.startswith("./.github/workflows/"):
        inner = _jobs(ROOT / called.removeprefix("./"))
        given = job.get("with", {})
        return [
            f"{name} / {c}"
            for inner_id, inner_job in inner.items()
            if _runs_for(inner_job, given)
            for c in check_contexts(inner_id, inner_job)
        ]
    matrix = job.get("strategy", {}).get("matrix", {})
    axes = [v for k, v in matrix.items() if k not in ("include", "exclude") and isinstance(v, list)]
    if not axes or "${{ matrix." in name:  # a name that uses the matrix gets no values appended
        return [name]
    return [f"{name} ({', '.join(str(v) for v in combo)})" for combo in itertools.product(*axes)]


def _reports(context: str, check: str) -> bool:
    """True if a job whose check name is ``context`` reports ``check``: an expression in it stands
    for any text (a matrix computed while the run starts, such as each target's engine builds)."""
    parts = re.split(r"\$\{\{.*?\}\}", context)
    return re.fullmatch(".+".join(re.escape(p) for p in parts), check) is not None


def test_there_are_workflows_and_composite_actions() -> None:
    assert WORKFLOWS and ACTIONS


@pytest.mark.parametrize("path", WORKFLOWS, ids=lambda p: p.name)
def test_every_action_is_pinned_to_a_commit(path: Path) -> None:
    loose = [f"{job_id}: {u}" for job_id, job in _jobs(path).items() for u in _loose(_uses(job))]
    assert not loose, f"pin these to a full commit SHA, with the version as a comment: {loose}"


@pytest.mark.parametrize("path", ACTIONS, ids=lambda p: p.parent.name)
def test_every_action_a_composite_action_uses_is_pinned_too(path: Path) -> None:
    loose = _loose(_uses(_load(path)["runs"]))
    assert not loose, f"pin these to a full commit SHA, with the version as a comment: {loose}"


@pytest.mark.parametrize("path", WORKFLOWS, ids=lambda p: p.name)
def test_every_job_has_a_time_limit(path: Path) -> None:
    missing = [
        job_id
        for job_id, job in _jobs(path).items()
        if "timeout-minutes" not in job and "uses" not in job  # a caller: its called jobs have one
    ]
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

    def is_required(context: str) -> bool:  # an expression stands for each of its values
        return any(_reports(context, check) for check in required)

    missing = {
        context
        for job_id, job in jobs.items()
        if any(is_required(c) for c in contexts[job_id])
        for needed in job.get("needs", [])
        for context in contexts[needed]
        if not is_required(context)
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
    never_reported = sorted(r for r in required if not any(_reports(c, r) for c in produced))
    assert not never_reported, (
        f"required by tools/github/main-ruleset.json but no pull-request job reports them: "
        f"{never_reported}. Rename them there too, then re-apply the ruleset "
        "(tools/github/apply-main-ruleset.ps1)."
    )


@pytest.mark.parametrize("workflow", ["ci.yml", "macos.yml"])
def test_nightly_alert_waits_for_every_ci_job(workflow: str) -> None:
    jobs = _jobs(ROOT / ".github" / "workflows" / workflow)
    others = set(jobs) - {"nightly-alert"}
    assert set(jobs["nightly-alert"]["needs"]) == others


def test_check_contexts_follow_github_naming() -> None:
    job = {"strategy": {"matrix": {"os": ["ubuntu-latest", "windows-latest"]}}}
    assert check_contexts("py-unit", job) == ["py-unit (ubuntu-latest)", "py-unit (windows-latest)"]
    assert check_contexts("audit", {}) == ["audit"]


def test_reusable_workflow_checks_are_named_after_the_caller() -> None:
    caller = {"name": "win-x64 engines", "uses": "./.github/workflows/engines.yml"}
    contexts = check_contexts("engines-win-x64", caller)
    assert any(_reports(c, "win-x64 engines / llama cpu") for c in contexts)
    assert not any(_reports(c, "macos-arm64 engines / llama cpu") for c in contexts)
    # The one-job build runs only for a caller that asks for it (macOS); the matrix only without.
    assert "win-x64 engines / all" not in contexts
    one_job = {**caller, "name": "macos-arm64 engines", "with": {"one_job": True}}
    assert "macos-arm64 engines / all" in check_contexts("engines-macos-arm64", one_job)
    assert not any("matrix" in c for c in check_contexts("engines-macos-arm64", one_job))
