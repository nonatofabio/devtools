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
from strandly.extensions import SHARED_SKILLS_DIR, selected_skill_packs, skills_source_dir
from strandly.plugins.goal import skill_goals_budget
from strandly.profiles import Profile
from strandly.skills import loader
from strandly.skills.goals import builtin_goals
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
    assert pack == {"research-intake", "research-triage", "replicate", "research-review", "lab-brief"}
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
    assert not set(skill.allowed_tools) - HARNESS_TOOLS
    assert "run_job" not in (skill_dir / "SKILL.md").read_text()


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


def test_replicate_has_one_verdict_table_that_every_file_uses():
    skill = (research.skills() / "replicate/SKILL.md").read_text()
    role = (research.skills() / "replicate/assets/roles/replicator.md").read_text()
    goals = (research.skills() / "replicate/GOALS.md").read_text()
    docs = (REPO / "docs" / "research-lab.md").read_text()
    verdicts = re.findall(r"^   \| \*\*(.+?)\*\* \|", skill, re.MULTILINE)
    assert verdicts == [
        "Insufficient information",
        "Needs a preregistered study",
        "Replicated",
        "Partially replicated",
        "Not replicated",
    ]
    verdict_line = next(line for line in role.splitlines() if line.startswith("VERDICT:"))
    for verdict in verdicts:
        assert verdict in verdict_line and f"`{verdict}`" in docs
    assert "skills/replicate/SKILL.md" in verdict_line and "verdict table in SKILL.md" in goals
    # No artifact: Path B decides alone; infeasible and reduced-scale runs have their own lines.
    assert "PATH A: not-provided" in role and "`not-provided`" in goals
    assert "SCALE: paper | reduced" in role and "infeasible" in role
    assert "## Replication: <the verdict from the table>" in skill


def test_research_review_handles_a_study_no_maintainer_approved():
    skill = (research.skills() / "research-review/SKILL.md").read_text()
    methods = (research.skills() / "research-review/assets/roles/methods.md").read_text()
    goals = (research.skills() / "research-review/GOALS.md").read_text()
    for text in (skill, methods, goals):
        assert "Freeze: not approved" in text
    assert "approved SHA (or `none`)" in skill and "`none` → PREREG.md at head is the" in methods
    assert "never a finding" in skill and "not a finding" in goals
    # Only the PI's approval freezes a study, so the agent's own review never approves.
    assert "event `COMMENT`" in skill and "Never submit an `APPROVE` review" in skill


def test_prereg_template_carries_a_strict_json_primary_job_spec():
    text = (research.skills() / "research-intake/assets/templates/PREREG.md").read_text()
    block = re.search(r"```job primary\n(.*?)\n```", text, re.DOTALL)
    assert block
    spec = json.loads(block.group(1))
    assert {"entrypoint", "analysis", "instance_type", "instance_count", "max_runtime_minutes"} <= set(spec)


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


def test_docs_name_the_persona_and_where_its_profile_key_comes_from():
    docs = (REPO / "docs" / "research-lab.md").read_text()
    assert "`strandly.research:persona`" in docs and "`persona` key" in docs
    assert "persona" not in json.loads(LAB_PROFILE.read_text())  # added once the profile key exists


def test_persona_is_the_lab_colleague_not_strandly():
    text = research.persona()
    assert text.startswith("# ") and len(text.splitlines()) <= 40
    assert "Strandly" not in text and "Strands Agents" not in text
    assert "exploratory" in text and "fabricate" in text


def test_the_example_lab_profile_is_the_example_profile_with_the_pack(monkeypatch):
    lab = json.loads(LAB_PROFILE.read_text())
    base = json.loads((REPO / "infra" / "example-profile.json").read_text())
    base["identity"].update(display_name="Example lab", github_login="example-lab", mention_handle="example-lab")
    base["deployment"]["name"] = "example-lab"
    base["client"]["command"] = "strandly-example-lab"
    base["skill_packs"] = [PACK]
    assert lab == base

    profile = Profile.load(LAB_PROFILE)
    assert profile.deployment is not None and profile.runtime_values()["STRANDLY_SKILL_PACKS"] == PACK
    assert load_client_profile(LAB_PROFILE).command == "strandly-example-lab"
    monkeypatch.delenv("STRANDLY_SKILL_PACKS", raising=False)
    monkeypatch.setenv("STRANDLY_PROFILE", str(LAB_PROFILE))
    assert selected_skill_packs() == (PACK,)
