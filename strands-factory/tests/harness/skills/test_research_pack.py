"""The research skill pack merges with the built-ins and follows the skill, role and profile rules."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
from strands.vended_plugins.skills import Skill

from strandly import research
from strandly.core.constants import (
    GOALS_MAX_ENGAGED_SKILLS,
    SKILLS_TOOL_NAME,
    SUBAGENT_SCOPABLE_TOOLS,
    SUBAGENT_UNGATED_TOOLS,
    UNSCOPED_BUILTIN_TOOLS,
)
from strandly.core.prompt.compose import persona_text
from strandly.extensions import SHARED_SKILLS_DIR, selected_skill_packs, skills_source_dir
from strandly.plugins.goal import skill_goals_budget
from strandly.profiles import Profile
from strandly.skills import loader
from strandly.skills.goals import builtin_goals
from strandly.tools.run_job import _JOB_FIELDS, _SPEC, RUN_JOB_TOOL_NAME
from strandly.tools.schedule import SCHEDULE_TOOL_NAME
from strandly.tools.subagent import load_roles
from strandly_cli.profile import load_client_profile

PACK = "strandly.research:skills"
REPO = Path(__file__).resolve().parents[3]
LAB_PROFILE = REPO / "infra" / "example-lab-profile.json"
BUILTIN = Path(loader.__file__).resolve().parent
MERGED = skills_source_dir(BUILTIN, (PACK,))
PACK_SKILLS = sorted(p.parent for p in research.skills().glob("*/SKILL.md"))
PACK_ROLES = sorted(research.skills().glob("*/assets/roles/*.md"))
# Every tool the harness builds for a top-level agent: a SKILL.md's allowed-tools may name these.
HARNESS_TOOLS = SUBAGENT_SCOPABLE_TOOLS | UNSCOPED_BUILTIN_TOOLS | {SKILLS_TOOL_NAME, SCHEDULE_TOOL_NAME}
# Judging roles must not edit what they judge; evidence roles must not post (the orchestrator does).
NO_WRITE_ROLES = [
    "research-triage/assessor",
    "research-review/methods",
    "research-review/statistics",
    "research-review/claims",
    "lab-brief/gatherer",
]
NO_GITHUB_ROLES = ["replicate/replicator", "research-review/reproducibility", "research-review/statistics"]
_REF = re.compile(r"skills/([a-z0-9_-]+/[A-Za-z0-9_./-]+\.md)")


def _role_name(path: Path) -> str:
    return f"{path.parts[-4]}/{path.stem}"


def test_the_pack_merges_with_every_builtin_skill_and_shadows_none():
    builtin = {p.parent.name for p in BUILTIN.glob("*/SKILL.md")}
    pack = {p.name for p in PACK_SKILLS}
    assert pack == {
        "research-intake", "research-triage", "replicate", "research-review", "lab-brief",
        "study", "baseline-refresh", "writeup", "lab-meeting",
    }
    assert not builtin & pack
    assert {p.parent.name for p in MERGED.glob("*/SKILL.md")} == builtin | pack
    assert (MERGED / SHARED_SKILLS_DIR / "work-product-emit.md").is_file()
    assert set(builtin_goals(MERGED)) >= pack


@pytest.fixture(params=PACK_SKILLS, ids=lambda p: p.name)
def skill_dir(request):
    return request.param


def test_skill_front_matter_names_its_directory_and_routes(skill_dir):
    skill = Skill.from_file(skill_dir, strict=True)
    assert skill.name == skill_dir.name
    assert "TRIGGER" in skill.description and "SKIP" in skill.description
    assert len(skill.description) <= 700  # resident in every prompt, like the built-ins
    assert len(skill.instructions.splitlines()) <= 500


def test_skill_allowed_tools_exist(skill_dir):
    skill = Skill.from_file(skill_dir)
    assert skill.allowed_tools
    assert not set(skill.allowed_tools) - HARNESS_TOOLS - {RUN_JOB_TOOL_NAME}


def test_only_study_starts_or_stops_a_job(skill_dir):
    text = (skill_dir / "SKILL.md").read_text()
    tools = set(Skill.from_file(skill_dir).allowed_tools or ())
    if skill_dir.name == "study":
        assert RUN_JOB_TOOL_NAME in tools and "`run_job start`" in text
        return
    # research-review reads the record with the read-only list action; no other skill uses run_job.
    assert (RUN_JOB_TOOL_NAME in tools) == (skill_dir.name == "research-review")
    calls = re.findall(r"run_job\(action=\"([a-z]+)\"", text)
    assert calls == (["list"] if skill_dir.name == "research-review" else []), calls
    assert not re.search(r"run_job[` ]+(start|stop)\b|action=\"(start|stop)\"", text)


def test_skill_ships_goals_the_critic_sees_whole(skill_dir):
    goals = (skill_dir / "GOALS.md").read_text().strip()
    assert goals.startswith(f"# Goals: {skill_dir.name}")
    assert len(goals) <= skill_goals_budget(GOALS_MAX_ENGAGED_SKILLS)


def test_every_path_and_role_a_pack_skill_names_resolves_in_the_merged_catalog():
    roles = load_roles(MERGED)
    for path in [*(d / "SKILL.md" for d in PACK_SKILLS), *PACK_ROLES]:
        text = path.read_text()
        for ref in _REF.findall(text):
            assert (MERGED / ref).is_file(), f"{path}: skills/{ref} does not exist"
        for name in re.findall(r'agent_type="([a-z0-9-]+/[a-z0-9-]+)"|`([a-z0-9-]+/[a-z0-9-]+)`', text):
            named = next(n for n in name if n)
            if named.split("/")[0] in {p.name for p in PACK_SKILLS}:
                assert named in roles, f"{path}: names role {named}, which does not exist"


@pytest.mark.parametrize("path", PACK_ROLES, ids=_role_name)
def test_role_parses_with_a_scope_subagent_accepts(path):
    preset = load_roles(MERGED)[_role_name(path)]
    assert preset.tools, "a pack role declares its tool scope"
    assert not set(preset.tools) - SUBAGENT_SCOPABLE_TOOLS - SUBAGENT_UNGATED_TOOLS
    assert (preset.instructions or "").startswith("# Role: ")
    assert len(path.read_text()) / 3.5 < 1_100  # one untruncated `read`, like the built-in roles


@pytest.mark.parametrize("name", NO_WRITE_ROLES)
def test_judging_roles_cannot_edit(name):
    assert not {"write", "edit"} & set(load_roles(MERGED)[name].tools or ())


@pytest.mark.parametrize("name", NO_GITHUB_ROLES)
def test_evidence_roles_cannot_reach_github(name):
    assert "use_github" not in set(load_roles(MERGED)[name].tools or ())


def test_research_review_routes_one_pass_to_another_model_family():
    text = (research.skills() / "research-review/SKILL.md").read_text()
    assert "`outside`" in text and "`advanced`" in text
    for role in ("methods", "statistics", "reproducibility", "claims"):
        assert f"`research-review/{role}`" in text


REPLICATE = research.skills() / "replicate"
COMPLETED = {"meets", "direction", "misses"}
# The verdict table in replicate/SKILL.md, one predicate per row, over (claim usable, Path A, Path B).
# A claim with no number, or no spread and no stated tolerance, is not usable and runs nothing.
VERDICT_RULES = {
    "Insufficient information": lambda ok, a, b: not ok or (not {a, b} & COMPLETED and "over-cap" not in {a, b}),
    "Needs a study": lambda ok, a, b: ok and not {a, b} & COMPLETED and "over-cap" in {a, b},
    "Replicated": lambda ok, a, b: ok and "meets" in {a, b},
    "Partially replicated": lambda ok, a, b: ok and "meets" not in {a, b} and "direction" in {a, b},
    "Not replicated": lambda ok, a, b: ok and {a, b} & COMPLETED == {"misses"},
}


def _path_statuses(path: str) -> list[str]:
    role = (REPLICATE / "assets/roles/replicator.md").read_text()
    line = next(line for line in role.splitlines() if line.startswith(f"PATH {path}: "))
    return line.split(": ", 1)[1].split(" — ")[0].split(" | ")


def test_every_replicate_outcome_gets_exactly_one_verdict():
    skill = (REPLICATE / "SKILL.md").read_text()
    assert re.findall(r"^   \| \*\*(.+?)\*\* \|", skill, re.MULTILINE) == list(VERDICT_RULES)
    a_statuses, b_statuses = _path_statuses("A"), _path_statuses("B")
    assert set(a_statuses) == {"not-provided", "over-cap", "blocked"} | COMPLETED
    assert set(b_statuses) == {"not-needed", "over-cap", "blocked"} | COMPLETED
    outcomes = [(False, None, None)]  # no number, or no spread and no stated tolerance
    outcomes += [(True, a, b) for a in a_statuses for b in b_statuses]  # includes over the cap
    reached = set()
    for outcome in outcomes:
        verdicts = [name for name, rule in VERDICT_RULES.items() if rule(*outcome)]
        assert len(verdicts) == 1, (outcome, verdicts)
        reached |= set(verdicts)
    assert reached == set(VERDICT_RULES)

    def verdict(*outcome):
        return next(name for name, rule in VERDICT_RULES.items() if rule(*outcome))

    # No path fits the cap: no run. No artifact: Path B decides alone.
    assert verdict(True, "not-provided", "over-cap") == verdict(True, "over-cap", "over-cap") == "Needs a study"
    assert verdict(True, "not-provided", "misses") == "Not replicated"
    assert verdict(True, "not-provided", "meets") == "Replicated"
    assert verdict(True, "direction", "misses") == "Partially replicated"  # the paths disagree
    assert verdict(True, "misses", "blocked") == "Not replicated"


def test_no_run_verdicts_use_a_template_whose_omitted_fields_goals_never_require():
    skill = (REPLICATE / "SKILL.md").read_text()
    goals = (REPLICATE / "GOALS.md").read_text()
    docs = (REPO / "docs" / "research-lab.md").read_text()
    short, result = re.findall(r"````markdown\n(.*?)````", skill, re.DOTALL)
    assert short.startswith("## Replication: <Insufficient information | Needs a study>")
    assert result.startswith("## Replication: <Replicated | Partially replicated | Not replicated>")
    assert all(f"`{name}`" in docs for name in VERDICT_RULES) and "verdict table in SKILL.md" in goals
    assert "preregistered" not in skill + goals + docs

    def fields(template: str) -> set[str]:
        return set(re.findall(r"\*\*([^*]+?)\.\*\*", template)) | set(re.findall(r"<summary>(.*?)</summary>", template))

    omitted = fields(result) - fields(short)
    assert {"Our result", "Exploratory probes", "Environment, script and output"} <= omitted
    terms = {part.strip().lower() for name in omitted for part in re.split(r",| and ", name)}
    run_only = "Replicated, Partially replicated and Not replicated:"
    bullets = [b for b in goals.split("\n- ")[1:] if not b.startswith(run_only)]
    assert len(bullets) < len(goals.split("\n- ")) - 1, "GOALS.md keeps run-only checks in one bullet"
    for bullet in bullets:
        assert not [t for t in terms if t in bullet.lower()], bullet


FREEZE_LINES = ("Freeze: approved at", "Freeze: void at", "Freeze: not approved", "Freeze: none (exploration only)")


def test_research_review_handles_a_study_no_maintainer_approved():
    skill = (research.skills() / "research-review/SKILL.md").read_text()
    methods = " ".join((research.skills() / "research-review/assets/roles/methods.md").read_text().split())
    goals = " ".join((research.skills() / "research-review/GOALS.md").read_text().split())
    for text in (skill, goals):
        assert all(line in text for line in FREEZE_LINES)
    assert "the validation SHA (or `none`)" in skill
    assert "`Freeze: not approved`: review VALIDATION.md as a plan" in methods
    assert "`Freeze: void at <S>`: a frozen file changed after S, a finding" in methods
    assert "never count the missing approval as a finding" in methods
    assert "A missing approval is never a finding" in " ".join(skill.split()) and "A missing approval is not a finding" in goals
    # Only the PI approves a study or a validation, so the agent's own review never approves.
    assert "event `COMMENT`" in skill and "Never submit an `APPROVE` review" in skill
    assert "PREREG" not in skill + methods + goals and "Confirmatory" not in skill + goals


ROLES = research.skills() / "research-review/assets/roles"


def test_research_review_grades_doubt_and_the_record():
    skill = " ".join((research.skills() / "research-review/SKILL.md").read_text().split())
    goals = " ".join((research.skills() / "research-review/GOALS.md").read_text().split())
    role = {p.stem: " ".join(p.read_text().split()) for p in ROLES.glob("*.md")}
    choices = "(resolution or scale, parameters, seeds, method, model, analysis)"
    assert choices in skill and choices in role["methods"]
    assert 'call `run_job(action="list", pr_url=<PR URL>, study=<study path>)`' in skill
    assert "Never call `run_job` with another action" in skill and "No other `run_job` action ran" in goals
    assert "record file" in skill and all("record file" in text for text in role.values())
    # methods: doubt, then the record (no lost line, each job's commit holds its plan, the untouched test).
    for token in ("A firm learning that no variation tested is a finding",
                  "git log --numstat --format= -- studies/<slug>/NOTEBOOK.md | awk '$2 != 0'",
                  "holds its `job <spec>` block and its entry's plan", "one line `Untouched: <arg> = <values>`",
                  "For `no arg`, read the code default instead", "a validation block must get a declared value", "No `Untouched:` line is a finding"):
        assert token in role["methods"], token
    for token in ("How many analyses, metrics or subsets", "Count the tests and the variations", "Decision rules", "Multiplicity"):
        assert token in role["statistics"], token
    for token in ("One alternative choice", "ALTERNATIVE CHOICE:", "Planted-defect negative control", "seeds the record shows no job used"):
        assert token in role["reproducibility"], token
    for token in ("traces to the committed job block, STUDY.md or VALIDATION.md", "traces to a job in the record and a file",
                  "cited as (`<job>` `<file>`)", "An accounting value", "traces to the record", "never as validated",
                  "Dead ends", "unreported job"):
        assert token in role["claims"], token
    assert "A null or negative result, or a dead end, is never a finding" in skill


TEMPLATES = research.skills() / "research-intake/assets/templates"


def _strict(body: str) -> dict:
    def no_duplicates(pairs: list) -> dict:
        assert len({k for k, _ in pairs}) == len(pairs), "duplicate key"
        return dict(pairs)

    def no_constant(name: str) -> None:
        raise AssertionError(name)

    return json.loads(body, object_pairs_hook=no_duplicates, parse_constant=no_constant)


def _blocks(name: str, kind: str) -> dict[str, dict]:
    text = (TEMPLATES / name).read_text()
    return {spec: _strict(body) for spec, body in re.findall(rf"^```{kind} ?(\S*)\n(.*?)^```", text, re.M | re.S)}


def test_templates_carry_strict_json_blocks_with_the_fields_run_job_accepts():
    names = {p.name for p in TEMPLATES.iterdir()}
    assert names == {"AGENDA.md", "FINDINGS.md", "STUDY.md", "NOTEBOOK.md", "VALIDATION.md", "RESULTS.md"}
    (budget,) = _blocks("STUDY.md", "budget").values()
    assert set(budget) == {"instance_hours"}
    assert isinstance(budget["instance_hours"], (int, float)) and budget["instance_hours"] > 0
    for name, spec in (("NOTEBOOK.md", "t1"), ("VALIDATION.md", "validate")):
        blocks = _blocks(name, "job")
        assert list(blocks) == [spec] and _SPEC.fullmatch(spec)
        assert _JOB_FIELDS <= set(blocks[spec]) <= _JOB_FIELDS | {"args"}, name
    assert not _blocks("NOTEBOOK.md", "budget") and not _blocks("VALIDATION.md", "budget")
    # An exploration analysis writes summary.json; a validation analysis writes verdicts.json.
    assert "`summary.json`" in (TEMPLATES / "NOTEBOOK.md").read_text()
    assert "`verdicts.json`" in (TEMPLATES / "VALIDATION.md").read_text()


def test_the_templates_hold_the_study_records_contract():
    study, notebook, validation, results, findings = (
        " ".join((TEMPLATES / n).read_text().split())
        for n in ("STUDY.md", "NOTEBOOK.md", "VALIDATION.md", "RESULTS.md", "FINDINGS.md")
    )
    assert "approves this study and the budget below" in study and "at most about a quarter" in study
    assert "never change or delete a pushed line" in notebook and "## T1: <short title>" in notebook
    for line in ("`Jobs:`", "`What we saw:`", "`What we learned:`", "`Next:`"):
        assert line in notebook, line
    assert "freezes this file, its job specs and the study code" in validation
    assert "voids the validation run" in validation and "Untouched: seed = 101" in validation
    assert "Validation: [VALIDATION.md](VALIDATION.md), approved by @<login> at <SHA> in #<PR>." in results
    assert "## Deviations from the validation plan" in results and "Exploratory results" not in results
    assert "| ID | Finding | Status | Effect | Interval | Evidence | Study |" in findings
    assert "`learning` (from exploration tests)" in findings and "Nobody edits an old row" in findings


def test_intake_skill_and_goals_agree_on_the_fallback_paths():
    skill = (research.skills() / "research-intake/SKILL.md").read_text()
    goals = (research.skills() / "research-intake/GOALS.md").read_text()
    # No AGENDA.md: say agenda fit is unverified and attach the template, in procedure, format and goals.
    assert "agenda fit is unverified" in skill and "Agenda fit unverified" in skill
    assert "agenda fit is" in goals and "unverified" in goals and "template" in goals
    # No web_search: discover through public APIs over web_fetch; every route failed means a draft only.
    for api in ("export.arxiv.org/api/query", "api.semanticscholar.org/graph/v1/paper/search"):
        assert api in skill
    assert "Not searched: <blocker>" in skill and "prior-work blocker" in goals
    # A citation needs an opened source; a search result is discovery only.
    assert "successful `web_fetch` result" in skill and "successful `web_fetch` result" in goals
    assert "`web_fetch` or `web_search`" not in goals
    # The probe sizes a budget in instance-hours; no power analysis is required.
    flat, flat_goals = " ".join(skill.split()), " ".join(goals.split())
    assert "No power analysis is required" in flat and "budget in instance-hours" in flat
    assert "**First test.**" in skill and "**What would change the plan.**" in skill and "H0" not in skill
    assert "first test takes at most about a quarter" in flat_goals and "STUDY.md commit" in flat_goals


def test_triage_asks_whether_the_budget_can_teach_us_something():
    skill = (research.skills() / "research-triage/SKILL.md").read_text()
    goals = (research.skills() / "research-triage/GOALS.md").read_text()
    assessor = (research.skills() / "research-triage/assets/roles/assessor.md").read_text()
    assert "| Learning | Can the budget teach us something?" in assessor and "| Power |" not in assessor
    assert "learning, cost, data licence" in " ".join(goals.split())
    assert "whether the budget can teach us something" in " ".join(skill.split())
    for text in (skill, goals):
        assert "no STUDY.md" in text and "PREREG" not in text


def test_docs_name_the_persona_and_the_profile_key_that_selects_it():
    docs = (REPO / "docs" / "research-lab.md").read_text()
    assert "`strandly.research:persona`" in docs and "`persona` key" in docs
    assert json.loads(LAB_PROFILE.read_text())["persona"] == "strandly.research:persona"


def test_persona_is_the_lab_colleague_not_strandly():
    text = research.persona()
    assert text.startswith("# ") and len(text.splitlines()) <= 40
    assert "Strandly" not in text and "Strands Agents" not in text
    flat = " ".join(text.split())
    for meaning in (
        "**Exploration is the work.**", "Every test runs as a recorded cloud job",
        "Report every variation, dead ends included", "**The PI approves the study and its budget.**",
        "A claim leaves the lab only through validation",
    ):
        assert meaning in flat, meaning
    for kept in ("**Candid", "**Calibrated.**", "**Never fabricate.**", "**Every number traces to a file.**",
                 "**Public data only.**", "**Humble.**"):
        assert kept in flat, kept
    assert "Never re-seed" not in flat and "confirmatory" not in flat.lower()


def test_the_example_lab_profile_is_the_example_profile_with_the_pack(monkeypatch):
    lab = json.loads(LAB_PROFILE.read_text())
    base = json.loads((REPO / "infra" / "example-profile.json").read_text())
    base["identity"].update(display_name="Example lab", github_login="example-lab", mention_handle="example-lab")
    base["deployment"]["name"] = "example-lab"
    base["client"]["command"] = "strandly-example-lab"
    base["skill_packs"] = [PACK]
    base["persona"] = "strandly.research:persona"
    assert lab == base

    profile = Profile.load(LAB_PROFILE)
    assert profile.deployment is not None and profile.runtime_values()["STRANDLY_SKILL_PACKS"] == PACK
    assert persona_text(profile.runtime_values()["STRANDLY_PERSONA"]) == research.persona().strip()
    assert load_client_profile(LAB_PROFILE).command == "strandly-example-lab"
    monkeypatch.delenv("STRANDLY_SKILL_PACKS", raising=False)
    monkeypatch.setenv("STRANDLY_PROFILE", str(LAB_PROFILE))
    assert selected_skill_packs() == (PACK,)
