#!/usr/bin/env -S python3 -I
"""Hermetic tests for bstack scripts/linear_issue_guard.py (Tickets P3 contract)."""

from __future__ import annotations

import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from typing import Any

SCRIPTS_DIR = Path(__file__).resolve().parent.parent / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import linear_issue_guard as guard  # noqa: E402


def valid_draft(**overrides: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "title": "Add guarded issue creation validator for workspace",
        "brief": (
            "Enforce actionable content, active project binding, human ownership or Triage "
            "routing, and duplicate detection before creating any Linear ticket. See docs/conventions.md."
        ),
        "verify": (
            "Run python3 -I tests/test_linear_issue_guard.py and confirm all contract "
            "proofs and controls pass with exit code 0."
        ),
        "project": "Workspace Governance",
        "owner": "owner@example.com",
        "labels": ["governance"],
        "invariants": ["No unassigned issues outside Triage"],
        "estimate": 2,
        "priority": 2,
    }
    base.update(overrides)
    return base


class FakeLinear:
    """In-memory Linear GraphQL fixture transport exercising the exact create_issue path.

    Also enforces Linear's actual GraphQL scalar types:
      - team(id: String!) requires `$teamId: String!`
      - workflowStates(filter: { team: { id: { eq: $teamId } } }) requires `$teamId: ID!`
    """

    def __init__(
        self,
        *,
        organization: dict[str, Any] | None = None,
        teams: list[dict[str, Any]] | None = None,
        issues_pages: list[dict[str, Any]] | None = None,
        projects: list[dict[str, Any]] | None = None,
        labels: list[dict[str, Any]] | None = None,
        members: list[dict[str, Any]] | None = None,
        states: list[dict[str, Any]] | None = None,
        parent_issue: dict[str, Any] | None = None,
        create_result: dict[str, Any] | None = None,
    ) -> None:
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.teams = teams
        self.organization = organization or {
            "id": "org-1",
            "urlKey": "example-org",
            "name": "Example Org",
        }
        self.issues_pages = issues_pages if issues_pages is not None else [
            {
                "nodes": [
                    {
                        "id": "iss-existing-1",
                        "identifier": "ENG-100",
                        "title": "Harden conversation bridge hook on macOS",
                    }
                ],
                "pageInfo": {"hasNextPage": False, "endCursor": None},
            }
        ]
        self.projects = projects if projects is not None else [
            {
                "id": "proj-1",
                "name": "Workspace Governance",
                "slugId": "workspace-governance",
                "archivedAt": None,
                "state": "started",
                "status": {"type": "started"},
                "initiatives": {
                    "nodes": [{"id": "init-1", "slugId": "meta-layer", "name": "Meta Layer"}]
                },
            },
            {
                "id": "proj-archived",
                "name": "Retired Project",
                "slugId": "retired-project",
                "archivedAt": "2026-01-01T00:00:00Z",
                "state": "completed",
                "status": {"type": "completed"},
                "initiatives": {"nodes": []},
            },
        ]
        self.labels = labels if labels is not None else [
            {"id": "lbl-gov", "name": "governance", "team": None},
            {"id": "lbl-sec", "name": "security", "team": {"id": "team-eng"}},
        ]
        self.members = members if members is not None else [
            {
                "id": "11111111-1111-4111-8111-111111111111",
                "email": "owner@example.com",
                "name": "Owner",
                "active": True,
                "app": False,
            },
            {
                "id": "22222222-2222-4222-8222-222222222222",
                "email": "inactive@example.com",
                "name": "Inactive",
                "active": False,
                "app": False,
            },
            {
                "id": "33333333-3333-4333-8333-333333333333",
                "email": "bot@example.com",
                "name": "Agent Bot",
                "active": True,
                "app": True,
            },
        ]
        self.states = states if states is not None else [
            {"id": "st-triage", "name": "Triage", "type": "triage"},
            {"id": "st-backlog", "name": "Backlog", "type": "backlog"},
        ]
        self.parent_issue = parent_issue or {
            "id": "iss-parent-1",
            "identifier": "ENG-900",
            "archivedAt": None,
            "team": {"id": "team-eng", "key": "ENG"},
            "project": self.projects[0],
        }
        self.create_result = create_result
        self.created_inputs: list[dict[str, Any]] = []

    def __call__(self, query: str, variables: dict[str, Any]) -> dict[str, Any]:
        self.calls.append((query, variables))
        if "organization {" in query:
            return {"organization": self.organization}
        if "teams(" in query:
            if self.teams is not None:
                return {"teams": {"nodes": self.teams}}
            if variables.get("key") == "ENG":
                return {"teams": {"nodes": [{"id": "team-eng", "key": "ENG", "name": "Engineering"}]}}
            return {"teams": {"nodes": []}}
        if "team(id: $teamId)" in query:
            # Linear schema strictly types team(id: String!)
            if "$teamId: String!" not in query:
                raise guard.GuardError('Linear GraphQL error: Variable "$teamId" of type "ID!" used in position expecting type "String!"')
            if "issues(first:" in query:
                cursor = variables.get("after")
                if cursor is None:
                    return {"team": {"issues": self.issues_pages[0]}}
                idx = int(cursor.replace("cursor-", ""))
                return {"team": {"issues": self.issues_pages[idx]}}
            if "members(first:" in query:
                return {
                    "team": {
                        "members": {
                            "nodes": self.members,
                            "pageInfo": {"hasNextPage": False, "endCursor": None},
                        }
                    }
                }
        if "issue(id:" in query:
            if self.parent_issue and variables.get("id") == self.parent_issue["identifier"]:
                return {"issue": self.parent_issue}
            return {"issue": None}
        if "projects(first:" in query:
            return {
                "projects": {
                    "nodes": self.projects,
                    "pageInfo": {"hasNextPage": False, "endCursor": None},
                }
            }
        if "issueLabels(" in query:
            return {
                "issueLabels": {
                    "nodes": self.labels,
                    "pageInfo": {"hasNextPage": False, "endCursor": None},
                }
            }
        if "workflowStates(" in query:
            if "$teamId: ID!" not in query:
                raise guard.GuardError('Linear GraphQL error: workflowStates expects $teamId: ID!')
            return {
                "workflowStates": {
                    "nodes": self.states,
                    "pageInfo": {"hasNextPage": False, "endCursor": None},
                }
            }
        if "issueCreate(" in query:
            self.created_inputs.append(variables["input"])
            if self.create_result is not None:
                return {"issueCreate": self.create_result}
            return {
                "issueCreate": {
                    "success": True,
                    "issue": {
                        "id": "iss-new-1",
                        "identifier": "ENG-4500",
                        "url": "https://linear.app/example/issue/ENG-4500",
                        "title": variables["input"]["title"],
                    },
                }
            }
        raise AssertionError(f"Unexpected GraphQL query: {query}")


class DraftValidationTests(unittest.TestCase):
    def test_valid_draft_passes_and_renders_sections(self) -> None:
        clean = guard.validate_draft(valid_draft())
        self.assertIn("## Agent brief\n", clean["description"])
        self.assertIn("## Verify\n", clean["description"])
        self.assertIn("## Invariants\n- No unassigned issues outside Triage", clean["description"])

    def test_domain_terms_todo_and_placeholder_allowed(self) -> None:
        clean = guard.validate_draft(
            valid_draft(
                title="Fix input placeholder overlap when moving issues to Todo",
                brief="Ensure UI input placeholder text does not overlap when transitioning issues from Backlog to Todo state.",
            )
        )
        self.assertIn("Todo", clean["title"])

    def test_stub_markers_rejected(self) -> None:
        for bad in (
            "TBD run tests later when CI finishes green",
            "TODO: fill in actual check command before merging",
            "Run <placeholder> test suite and confirm exit zero",
            "FIXME verify output later after deploy completes",
        ):
            with self.assertRaisesRegex(guard.GuardError, "Placeholder text"):
                guard.validate_draft(valid_draft(verify=bad))

    def test_triage_route_allows_zero_estimate(self) -> None:
        clean = guard.validate_draft(valid_draft(owner="Triage", estimate=0))
        self.assertEqual(clean["owner"], "Triage")
        self.assertEqual(clean["estimate"], 0)

    def test_assigned_owner_rejects_zero_estimate(self) -> None:
        with self.assertRaisesRegex(guard.GuardError, "Estimate `0`"):
            guard.validate_draft(valid_draft(owner="owner@example.com", estimate=0))

    def test_unicode_words_not_split_into_extra_tokens(self) -> None:
        with self.assertRaisesRegex(guard.GuardError, "Insufficient detail in `title`"):
            guard.validate_draft(valid_draft(title="Añadir opción rápida"))

    def test_malformed_non_string_project_rejected_even_with_parent(self) -> None:
        with self.assertRaisesRegex(guard.GuardError, "Invalid `project`"):
            guard.validate_draft(valid_draft(project={"id": "proj-invalid"}, parent="ENG-900"))

    def test_h2_heading_at_start_of_verify_cannot_empty_verify_section(self) -> None:
        bad_verify = "## Smoke test\nRun the issue guard test suite and confirm exit code zero."
        with self.assertRaisesRegex(guard.GuardError, r"rendered\.## Verify"):
            guard.validate_draft(valid_draft(verify=bad_verify))

    def test_html_comment_spanning_fence_and_unclosed_comment_rejected(self) -> None:
        with self.assertRaisesRegex(guard.GuardError, "unclosed HTML comment"):
            guard.validate_draft(
                valid_draft(verify="<!-- Run the test suite and confirm exit code zero")
            )
        with self.assertRaisesRegex(guard.GuardError, "unclosed HTML comment|Missing|required"):
            guard.validate_draft(
                valid_draft(
                    brief="Enforce actionable ticket content and active project binding.\n<!--\n```sh\necho x\n```",
                    verify="-->\nRun the test suite and confirm exit code zero.",
                )
            )
        commented_template = {
            "team": "ENG",
            "title": "Hidden markdown template inside HTML comment with code fence",
            "description": """<!--
## Agent brief
Enforce actionable ticket content and active project binding today.
```sh
echo template
```
## Verify
Run test suite and confirm zero exit.
-->""",
            "project": "Workspace Governance",
            "assignee": "owner@example.com",
            "labels": ["governance"],
        }
        with self.assertRaisesRegex(guard.GuardError, "Missing `## Agent brief`"):
            guard.validate_mcp_save_issue_payload(commented_template)
        commented_fence_ok = {
            "team": "ENG",
            "title": "Valid description preceded by commented-out fence opener",
            "description": """<!-- ```sh -->
## Agent brief
Enforce actionable ticket content and active project binding today.

## Verify
Run python3 -I tests/test_linear_issue_guard.py and confirm exit zero.""",
            "project": "Workspace Governance",
            "assignee": "owner@example.com",
            "labels": ["governance"],
        }
        res = guard.validate_mcp_save_issue_payload(commented_fence_ok)
        self.assertEqual(res["mode"], "create")

    def test_inline_code_comment_marker_allowed_and_setext_or_indented_headings_handled(self) -> None:
        # Inline backtick `<!--` in Verify is literal code, not an unclosed HTML comment
        ok = guard.validate_draft(
            valid_draft(verify="Run grep for the literal `<!--` marker and confirm one result.")
        )
        self.assertIn("`<!--`", ok["verify"])

        # Setext H1 following empty Verify must not bleed into Verify
        setext_payload = {
            "team": "ENG",
            "title": "Empty verify followed by Setext H1 heading",
            "description": """## Agent brief
Enforce actionable ticket content, active project binding, and owner routing.

## Verify

Release notes
=============
This release ships the new workspace routing workflow.""",
            "project": "Workspace Governance",
            "assignee": "owner@example.com",
            "labels": ["governance"],
        }
        with self.assertRaisesRegex(guard.GuardError, "Missing actionable ticket content"):
            guard.validate_mcp_save_issue_payload(setext_payload)

        # Headings indented inside a list item are not top-level H2 sections
        list_payload = {
            "team": "ENG",
            "title": "Headings nested inside markdown list item",
            "description": """- Example issue:
  ## Agent brief
  Enforce actionable ticket content, active project binding, and owner routing.
  ## Verify
  Run python3 -I tests/test_linear_issue_guard.py and confirm exit zero.""",
            "project": "Workspace Governance",
            "assignee": "owner@example.com",
            "labels": ["governance"],
        }
        with self.assertRaisesRegex(guard.GuardError, "Missing `## Agent brief`"):
            guard.validate_mcp_save_issue_payload(list_payload)

    def test_raw_html_pre_block_cannot_satisfy_headings_and_atx_closing_hashes_accepted(self) -> None:
        pre_payload = {
            "team": "ENG",
            "title": "Headings wrapped inside raw HTML pre block",
            "description": """<pre>
## Agent brief
Enforce actionable ticket content, active project binding, and owner routing.

## Verify
Run python3 -I tests/test_linear_issue_guard.py and confirm exit zero.
</pre>""",
            "project": "Workspace Governance",
            "assignee": "owner@example.com",
            "labels": ["governance"],
        }
        with self.assertRaisesRegex(guard.GuardError, "Missing `## Agent brief`"):
            guard.validate_mcp_save_issue_payload(pre_payload)

        atx_closing = {
            "team": "ENG",
            "title": "Valid headings with optional ATX closing hashes",
            "description": """## Agent brief ##
Enforce actionable ticket content, active project binding, and owner routing.

## Verify ##
Run python3 -I tests/test_linear_issue_guard.py and confirm exit zero.""",
            "project": "Workspace Governance",
            "assignee": "owner@example.com",
            "labels": ["governance"],
        }
        res = guard.validate_mcp_save_issue_payload(atx_closing)
        self.assertEqual(res["mode"], "create")

        conflict_labels = dict(atx_closing)
        conflict_labels["labelIds"] = ["other-label"]
        with self.assertRaisesRegex(guard.GuardError, "Conflicting `labels` and `labelIds`"):
            guard.validate_mcp_save_issue_payload(conflict_labels)

    def test_empty_fence_with_long_info_string_cannot_satisfy_verify(self) -> None:
        with self.assertRaisesRegex(guard.GuardError, r"rendered\.## Verify"):
            guard.validate_draft(
                valid_draft(
                    verify='```bash title="Run the targeted regression test suite"\n```'
                )
            )

    def test_mcp_conflicting_aliases_and_malformed_label_ids_rejected(self) -> None:
        conflict_state = {
            "team": "ENG",
            "title": "Add guarded Linear issue validator for workspace",
            "description": """## Agent brief
Enforce actionable ticket content, active project binding, and owner routing.

## Verify
Run python3 -I tests/test_linear_issue_guard.py and confirm exit code 0.""",
            "project": "Workspace Governance",
            "state": "Triage",
            "stateId": "st-backlog",
            "labels": ["governance"],
        }
        with self.assertRaisesRegex(guard.GuardError, "Conflicting `state`.*`stateId`"):
            guard.validate_mcp_save_issue_payload(conflict_state)

        bad_label_ids = {
            "team": "ENG",
            "title": "Add guarded Linear issue validator for workspace",
            "description": """## Agent brief
Enforce actionable ticket content, active project binding, and owner routing.

## Verify
Run python3 -I tests/test_linear_issue_guard.py and confirm exit code 0.""",
            "project": "Workspace Governance",
            "assignee": "owner@example.com",
            "labels": ["governance"],
            "labelIds": [],
        }
        with self.assertRaisesRegex(guard.GuardError, "labelIds"):
            guard.validate_mcp_save_issue_payload(bad_label_ids)

    def test_mcp_malformed_alias_not_masked_by_valid_twin(self) -> None:
        bad_alias = {
            "team": False,
            "teamId": "ENG",
            "title": "Add guarded Linear issue validator for workspace",
            "description": """## Agent brief
Enforce actionable ticket content, active project binding, and owner routing.

## Verify
Run python3 -I tests/test_linear_issue_guard.py and confirm exit code 0.""",
            "project": "Workspace Governance",
            "assignee": "owner@example.com",
            "labels": ["governance"],
        }
        with self.assertRaisesRegex(guard.GuardError, "Invalid `team`"):
            guard.validate_mcp_save_issue_payload(bad_alias)

    def test_html_comment_only_verify_or_unclosed_verify_fence_rejected(self) -> None:
        with self.assertRaisesRegex(guard.GuardError, r"rendered\.## Verify"):
            guard.validate_draft(
                valid_draft(verify="<!-- Run python3 tests and verify everything passes green -->")
            )
        with self.assertRaisesRegex(guard.GuardError, "unclosed fenced code block"):
            guard.validate_draft(
                valid_draft(
                    verify="Run python3 tests and confirm exit zero.\n```text\nunclosed fence",
                    invariants=["No unassigned issues outside Triage"],
                )
            )

    def test_unclosed_fence_in_brief_rejected(self) -> None:
        bad_brief = "Enforce actionable ticket content and project binding before creating tickets.\n```text\nexample only"
        with self.assertRaisesRegex(guard.GuardError, "unclosed fenced code block"):
            guard.validate_draft(valid_draft(brief=bad_brief))

    def test_short_fields_rejected(self) -> None:
        with self.assertRaisesRegex(guard.GuardError, "Insufficient detail in `title`"):
            guard.validate_draft(valid_draft(title="Fix bug"))
        with self.assertRaisesRegex(guard.GuardError, "Insufficient detail in `brief`"):
            guard.validate_draft(valid_draft(brief="Fix the thing now"))

    def test_missing_project_and_parent_rejected(self) -> None:
        with self.assertRaisesRegex(guard.GuardError, "Missing scope binding"):
            guard.validate_draft(valid_draft(project=None, parent=None))

    def test_missing_or_invalid_owner_rejected(self) -> None:
        with self.assertRaisesRegex(guard.GuardError, "Missing accountability"):
            guard.validate_draft(valid_draft(owner=""))
        with self.assertRaisesRegex(guard.GuardError, "Invalid `owner`"):
            guard.validate_draft(valid_draft(owner="unassigned"))

    def test_empty_labels_rejected(self) -> None:
        with self.assertRaisesRegex(guard.GuardError, "at least one verified label"):
            guard.validate_draft(valid_draft(labels=[]))


class McpPayloadGuardTests(unittest.TestCase):
    def test_valid_mcp_create_payload_passes_with_offline_scope(self) -> None:
        payload = {
            "team": "ENG",
            "title": "Add guarded Linear issue validator for workspace",
            "description": """## Agent brief
Enforce actionable ticket content, active project binding, and owner routing.

## Verify
Run python3 -I tests/test_linear_issue_guard.py and confirm exit code 0.""",
            "project": "Workspace Governance",
            "assignee": "owner@example.com",
            "labels": ["governance"],
        }
        res = guard.validate_mcp_save_issue_payload(payload)
        self.assertEqual(res["mode"], "create")
        self.assertEqual(res["scope"], "offline_schema_only")

    def test_mcp_create_missing_team_rejected(self) -> None:
        payload = {
            "title": "Add guarded Linear issue validator for workspace",
            "description": """## Agent brief
Enforce actionable ticket content, active project binding, and owner routing.

## Verify
Run python3 -I tests/test_linear_issue_guard.py and confirm exit code 0.""",
            "project": "Workspace Governance",
            "assignee": "owner@example.com",
            "labels": ["governance"],
        }
        with self.assertRaisesRegex(guard.GuardError, "Missing `team`"):
            guard.validate_mcp_save_issue_payload(payload)

    def test_mcp_create_invalid_assignee_rejected(self) -> None:
        payload = {
            "team": "ENG",
            "title": "Add guarded Linear issue validator for workspace",
            "description": """## Agent brief
Enforce actionable ticket content, active project binding, and owner routing.

## Verify
Run python3 -I tests/test_linear_issue_guard.py and confirm exit code 0.""",
            "project": "Workspace Governance",
            "assignee": "unassigned",
            "labels": ["governance"],
        }
        with self.assertRaisesRegex(guard.GuardError, "Invalid `assignee`"):
            guard.validate_mcp_save_issue_payload(payload)

    def test_mcp_triage_rejects_malformed_non_string_assignee(self) -> None:
        payload = {
            "team": "ENG",
            "title": "Evaluate semantic duplicate scoring for incoming Linear tickets",
            "description": """## Agent brief
Assess whether semantic embeddings improve duplicate recall over token Jaccard.

## Verify
Produce benchmark table comparing precision and recall on 50 archived issues.""",
            "project": "Workspace Governance",
            "assignee": 42,
            "state": "Triage",
            "labels": ["governance"],
        }
        with self.assertRaisesRegex(guard.GuardError, "Invalid `assignee`"):
            guard.validate_mcp_save_issue_payload(payload)

    def test_mcp_create_malformed_non_string_state_rejected(self) -> None:
        payload = {
            "team": "ENG",
            "title": "Add guarded Linear issue validator for workspace",
            "description": """## Agent brief
Enforce actionable ticket content, active project binding, and owner routing.

## Verify
Run python3 -I tests/test_linear_issue_guard.py and confirm exit code 0.""",
            "project": "Workspace Governance",
            "assignee": "owner@example.com",
            "state": 42,
            "labels": ["governance"],
        }
        with self.assertRaisesRegex(guard.GuardError, "Invalid `state`"):
            guard.validate_mcp_save_issue_payload(payload)

    def test_mcp_create_routed_to_triage_passes(self) -> None:
        payload = {
            "team": "ENG",
            "title": "Evaluate semantic duplicate scoring for incoming Linear tickets",
            "description": """## Agent brief
Assess whether semantic embeddings improve duplicate recall over token Jaccard.

## Verify
Produce benchmark table comparing precision and recall on 50 archived issues.""",
            "project": "Workspace Governance",
            "state": "Triage",
            "labels": ["governance"],
        }
        res = guard.validate_mcp_save_issue_payload(payload)
        self.assertEqual(res["state"], "Triage")

    def test_mcp_create_unassigned_outside_triage_rejected(self) -> None:
        payload = {
            "team": "ENG",
            "title": "Add guarded Linear issue validator for workspace",
            "description": """## Agent brief
Enforce actionable ticket content, active project binding, and owner routing.

## Verify
Run python3 -I tests/test_linear_issue_guard.py and confirm exit code 0.""",
            "project": "Workspace Governance",
            "state": "Backlog",
            "labels": ["governance"],
        }
        with self.assertRaisesRegex(guard.GuardError, "Unassigned issue outside Triage"):
            guard.validate_mcp_save_issue_payload(payload)

    def test_mcp_create_nested_info_fence_does_not_close_outer_fence(self) -> None:
        payload = {
            "team": "ENG",
            "title": "Document nested markdown fence example for contributors",
            "description": """Example only:

```markdown
```markdown
## Agent brief
Enforce actionable ticket content, active project binding, and owner routing for new issues.

## Verify
Run python3 -I tests/test_linear_issue_guard.py and confirm exit code 0.
```""",
            "project": "Workspace Governance",
            "assignee": "owner@example.com",
            "labels": ["governance"],
        }
        with self.assertRaisesRegex(guard.GuardError, "Missing `## Agent brief`"):
            guard.validate_mcp_save_issue_payload(payload)

    def test_mcp_create_ignores_headings_inside_fenced_code_blocks(self) -> None:
        payload = {
            "team": "ENG",
            "title": "Document ticket template markdown format for contributors",
            "description": """Example template only:

```markdown
## Agent brief
Enforce actionable ticket content, active project binding, and owner routing for new issues.

## Verify
Run python3 -I tests/test_linear_issue_guard.py and confirm exit code 0.
```""",
            "project": "Workspace Governance",
            "assignee": "owner@example.com",
            "labels": ["governance"],
        }
        with self.assertRaisesRegex(guard.GuardError, "Missing `## Agent brief`"):
            guard.validate_mcp_save_issue_payload(payload)

    def test_mcp_create_missing_verify_section_rejected(self) -> None:
        payload = {
            "team": "ENG",
            "title": "Add guarded Linear issue validator for workspace",
            "description": """## Agent brief
Enforce actionable ticket content, active project binding, and owner routing.""",
            "project": "Workspace Governance",
            "assignee": "owner@example.com",
            "labels": ["governance"],
        }
        with self.assertRaisesRegex(guard.GuardError, "Missing `## Verify`"):
            guard.validate_mcp_save_issue_payload(payload)

    def test_mcp_rejects_html_comment_headings_h1_bleed_and_non_string_id(self) -> None:
        html_comment_payload = {
            "team": "ENG",
            "title": "Hidden markdown sections inside HTML comment",
            "description": """<!--
## Agent brief
Enforce actionable ticket content, active project binding, and owner routing for new issues.

## Verify
Run python3 -I tests/test_linear_issue_guard.py and confirm exit code 0.
-->""",
            "project": "Workspace Governance",
            "assignee": "owner@example.com",
            "labels": ["governance"],
        }
        with self.assertRaisesRegex(guard.GuardError, "Missing `## Agent brief`"):
            guard.validate_mcp_save_issue_payload(html_comment_payload)

        h1_bleed_payload = {
            "team": "ENG",
            "title": "Empty verify followed by H1 release notes heading",
            "description": """## Agent brief
Enforce actionable ticket content, active project binding, and owner routing for new issues.

## Verify

# Release notes
Ships the new guarded ticket workflow with full test coverage.""",
            "project": "Workspace Governance",
            "assignee": "owner@example.com",
            "labels": ["governance"],
        }
        with self.assertRaisesRegex(guard.GuardError, "Missing actionable ticket content"):
            guard.validate_mcp_save_issue_payload(h1_bleed_payload)

        bad_id_payload = {
            "id": 42,
            "team": "ENG",
            "title": "Add guarded Linear issue validator for workspace",
            "description": """## Agent brief
Enforce actionable ticket content, active project binding, and owner routing.

## Verify
Run python3 -I tests/test_linear_issue_guard.py and confirm exit code 0.""",
            "project": "Workspace Governance",
            "assignee": "owner@example.com",
            "labels": ["governance"],
        }
        with self.assertRaisesRegex(guard.GuardError, "Invalid `id`"):
            guard.validate_mcp_save_issue_payload(bad_id_payload)

    def test_mcp_existing_issue_update_passes_without_creation_fields(self) -> None:
        res = guard.validate_mcp_save_issue_payload({"id": "ENG-4500", "state": "Done"})
        self.assertEqual(res["mode"], "update")


class LiveCreateGuardTests(unittest.TestCase):
    def test_create_issue_succeeds_with_workspace_and_team_pin(self) -> None:
        fake = FakeLinear()
        issue = guard.create_issue(
            valid_draft(),
            team_key="ENG",
            transport=fake,
            workspace_slug="example-org",
            team_id_pin="team-eng",
            initiative_slug="meta-layer",
        )
        self.assertEqual(issue["identifier"], "ENG-4500")
        self.assertEqual(len(fake.created_inputs), 1)
        sent = fake.created_inputs[0]
        self.assertEqual(sent["projectId"], "proj-1")
        self.assertEqual(sent["assigneeId"], "11111111-1111-4111-8111-111111111111")
        self.assertEqual(sent["labelIds"], ["lbl-gov"])
        self.assertNotIn("stateId", sent)

    def test_unpinned_create_fails_closed(self) -> None:
        fake = FakeLinear()
        with self.assertRaisesRegex(guard.GuardError, "Missing target pin"):
            guard.create_issue(valid_draft(), team_key="ENG", transport=fake)
        self.assertEqual(fake.created_inputs, [])

    def test_malformed_project_id_or_missing_archived_at_fails_closed(self) -> None:
        fake_null_id = FakeLinear(
            projects=[{
                "id": None,
                "name": "Workspace Governance",
                "slugId": "workspace-governance",
                "archivedAt": None,
                "status": {"type": "started"},
                "initiatives": {"nodes": []},
            }]
        )
        with self.assertRaisesRegex(guard.GuardError, "missing a valid Linear ID"):
            guard.create_issue(
                valid_draft(), team_key="ENG", transport=fake_null_id, workspace_slug="example-org"
            )
        fake_no_archived = FakeLinear(
            projects=[{
                "id": "proj-1",
                "name": "Workspace Governance",
                "slugId": "workspace-governance",
                "status": {"type": "started"},
                "initiatives": {"nodes": []},
            }]
        )
        with self.assertRaisesRegex(guard.GuardError, "missing archive status"):
            guard.create_issue(
                valid_draft(), team_key="ENG", transport=fake_no_archived, workspace_slug="example-org"
            )
        self.assertEqual(fake_null_id.created_inputs, [])
        self.assertEqual(fake_no_archived.created_inputs, [])

    def test_malformed_boolean_workspace_url_key_fails_closed(self) -> None:
        fake = FakeLinear(organization={"id": "org-other", "urlKey": True, "name": "Other"})
        with self.assertRaisesRegex(guard.GuardError, "missing string `urlKey`"):
            guard.create_issue(valid_draft(), team_key="ENG", transport=fake, workspace_slug="true")
        self.assertEqual(fake.created_inputs, [])

    def test_workspace_or_team_id_mismatch_fails_closed(self) -> None:
        fake = FakeLinear()
        with self.assertRaisesRegex(guard.GuardError, "Workspace mismatch"):
            guard.create_issue(
                valid_draft(),
                team_key="ENG",
                transport=fake,
                workspace_slug="other-org",
            )
        with self.assertRaisesRegex(guard.GuardError, "Team ID mismatch"):
            guard.create_issue(
                valid_draft(),
                team_key="ENG",
                transport=fake,
                team_id_pin="team-other",
            )
        self.assertEqual(fake.created_inputs, [])

    def test_create_issue_routes_triage_to_verified_triage_state(self) -> None:
        fake = FakeLinear()
        guard.create_issue(
            valid_draft(owner="Triage", estimate=0),
            team_key="ENG",
            transport=fake,
            workspace_slug="example-org",
        )
        sent = fake.created_inputs[0]
        self.assertEqual(sent["stateId"], "st-triage")
        self.assertNotIn("assigneeId", sent)

    def test_parent_inherited_project_honors_initiative_requirement(self) -> None:
        fake = FakeLinear()
        # Passes when initiative matches parent's project initiative
        guard.create_issue(
            valid_draft(project=None, parent="ENG-900"),
            team_key="ENG",
            transport=fake,
            workspace_slug="example-org",
            initiative_slug="meta-layer",
        )
        self.assertEqual(fake.created_inputs[0]["parentId"], "iss-parent-1")
        self.assertEqual(fake.created_inputs[0]["projectId"], "proj-1")

        # Fails closed when parent's project is outside the required initiative
        with self.assertRaisesRegex(guard.GuardError, "does not belong to required initiative"):
            guard.create_issue(
                valid_draft(project=None, parent="ENG-900"),
                team_key="ENG",
                transport=fake,
                workspace_slug="example-org",
                initiative_slug="other-initiative",
            )
        self.assertEqual(len(fake.created_inputs), 1)

    def test_duplicate_detected_across_paginated_catalog(self) -> None:
        fake = FakeLinear(
            issues_pages=[
                {
                    "nodes": [
                        {"id": "1", "identifier": "ENG-1", "title": "Completely unrelated task here"}
                    ],
                    "pageInfo": {"hasNextPage": True, "endCursor": "cursor-1"},
                },
                {
                    "nodes": [
                        {
                            "id": "2",
                            "identifier": "ENG-2",
                            "title": "Add guarded issue creation validator for workspace",
                        }
                    ],
                    "pageInfo": {"hasNextPage": False, "endCursor": None},
                },
            ]
        )
        with self.assertRaisesRegex(guard.GuardError, "Potential duplicate of existing issue ENG-2"):
            guard.create_issue(valid_draft(), team_key="ENG", transport=fake, workspace_slug="example-org")
        self.assertEqual(fake.created_inputs, [])

    def test_incomplete_catalog_and_bad_pageinfo_fail_closed(self) -> None:
        # Missing pageInfo
        fake_no_pi = FakeLinear(issues_pages=[{"nodes": []}])
        with self.assertRaisesRegex(guard.GuardError, "missing pageInfo"):
            guard.create_issue(valid_draft(), team_key="ENG", transport=fake_no_pi, workspace_slug="example-org")

        # Non-boolean hasNextPage (0)
        fake_int_pi = FakeLinear(
            issues_pages=[{"nodes": [], "pageInfo": {"hasNextPage": 0, "endCursor": None}}]
        )
        with self.assertRaisesRegex(guard.GuardError, "non-boolean hasNextPage"):
            guard.create_issue(valid_draft(), team_key="ENG", transport=fake_int_pi, workspace_slug="example-org")

        fake_no_cursor_key = FakeLinear(
            issues_pages=[{"nodes": [], "pageInfo": {"hasNextPage": False}}]
        )
        with self.assertRaisesRegex(guard.GuardError, "missing `pageInfo.endCursor`"):
            guard.create_issue(valid_draft(), team_key="ENG", transport=fake_no_cursor_key, workspace_slug="example-org")

        # Issue node missing title
        fake_no_title = FakeLinear(
            issues_pages=[
                {
                    "nodes": [{"id": "1", "identifier": "ENG-1"}],
                    "pageInfo": {"hasNextPage": False, "endCursor": None},
                }
            ]
        )
        with self.assertRaisesRegex(guard.GuardError, "missing a title"):
            guard.create_issue(valid_draft(), team_key="ENG", transport=fake_no_title, workspace_slug="example-org")

        # Cursor loop
        fake_loop = FakeLinear(
            issues_pages=[{"nodes": [], "pageInfo": {"hasNextPage": True, "endCursor": "cursor-0"}}]
        )
        with self.assertRaisesRegex(guard.GuardError, "broken pagination cursor"):
            guard.create_issue(valid_draft(), team_key="ENG", transport=fake_loop, workspace_slug="example-org")

    def test_archived_project_rejected(self) -> None:
        fake = FakeLinear()
        with self.assertRaisesRegex(guard.GuardError, "archived"):
            guard.create_issue(
                valid_draft(project="Retired Project"),
                team_key="ENG",
                transport=fake,
                workspace_slug="example-org",
            )

    def test_parent_missing_id_or_archived_at_fails_closed(self) -> None:
        fake_no_arch = FakeLinear(
            parent_issue={
                "id": "iss-parent-1",
                "identifier": "ENG-900",
                "team": {"id": "team-eng", "key": "ENG"},
                "project": FakeLinear().projects[0],
            }
        )
        with self.assertRaisesRegex(guard.GuardError, "missing archive status"):
            guard.create_issue(
                valid_draft(project=None, parent="ENG-900"),
                team_key="ENG",
                transport=fake_no_arch,
                workspace_slug="example-org",
            )
        fake_null_id = FakeLinear(
            parent_issue={
                "id": None,
                "identifier": "ENG-900",
                "archivedAt": None,
                "team": {"id": "team-eng", "key": "ENG"},
                "project": FakeLinear().projects[0],
            }
        )
        with self.assertRaisesRegex(guard.GuardError, "missing a valid Linear ID"):
            guard.create_issue(
                valid_draft(project=None, parent="ENG-900"),
                team_key="ENG",
                transport=fake_null_id,
                workspace_slug="example-org",
            )

    def test_parent_identifier_mismatch_fails_closed(self) -> None:
        fake = FakeLinear()
        orig_call = fake.__call__
        def mismatched(query: str, variables: dict[str, Any]) -> dict[str, Any]:
            if "issue(id:" in query:
                return {"issue": fake.parent_issue}  # returns ENG-900 even when ENG-901 asked
            return orig_call(query, variables)
        with self.assertRaisesRegex(guard.GuardError, "Parent issue mismatch"):
            guard.create_issue(
                valid_draft(project=None, parent="ENG-901"),
                team_key="ENG",
                transport=mismatched,
                workspace_slug="example-org",
            )

    def test_label_missing_team_scope_or_id_fails_closed(self) -> None:
        # Even alongside a valid label, a malformed sibling entry must fail closed (cannot hide ambiguity).
        fake_no_scope = FakeLinear(
            labels=[
                {"id": "lbl-gov-1", "name": "governance", "team": None},
                {"id": "lbl-gov-2", "name": "governance"},
            ]
        )
        with self.assertRaisesRegex(guard.GuardError, "missing required `name` or `team` scope"):
            guard.create_issue(
                valid_draft(), team_key="ENG", transport=fake_no_scope, workspace_slug="example-org"
            )
        fake_null_id = FakeLinear(labels=[{"id": None, "name": "governance", "team": None}])
        with self.assertRaisesRegex(guard.GuardError, "missing a valid Linear ID"):
            guard.create_issue(
                valid_draft(), team_key="ENG", transport=fake_null_id, workspace_slug="example-org"
            )

    def test_owner_or_triage_null_id_fails_closed(self) -> None:
        fake_null_owner = FakeLinear(
            members=[{"id": None, "email": "owner@example.com", "active": True, "app": False}]
        )
        with self.assertRaisesRegex(guard.GuardError, "missing a valid Linear ID"):
            guard.create_issue(
                valid_draft(), team_key="ENG", transport=fake_null_owner, workspace_slug="example-org"
            )
        fake_null_triage = FakeLinear(states=[{"id": None, "name": "Triage", "type": "triage"}])
        with self.assertRaisesRegex(guard.GuardError, "missing a valid Linear ID"):
            guard.create_issue(
                valid_draft(owner="Triage", estimate=0),
                team_key="ENG",
                transport=fake_null_triage,
                workspace_slug="example-org",
            )

    def test_unknown_label_rejected(self) -> None:
        fake = FakeLinear()
        with self.assertRaisesRegex(guard.GuardError, "Label `nonexistent`"):
            guard.create_issue(
                valid_draft(labels=["nonexistent"]),
                team_key="ENG",
                transport=fake,
                workspace_slug="example-org",
            )

    def test_inactive_missing_active_or_app_owner_rejected(self) -> None:
        # Inactive human
        fake = FakeLinear()
        with self.assertRaisesRegex(guard.GuardError, "active human team member"):
            guard.create_issue(valid_draft(owner="inactive@example.com"), team_key="ENG", transport=fake, workspace_slug="example-org")

        # App/bot user (active=True, app=True)
        with self.assertRaisesRegex(guard.GuardError, "active human team member"):
            guard.create_issue(valid_draft(owner="bot@example.com"), team_key="ENG", transport=fake, workspace_slug="example-org")

        # Missing active flag
        fake_missing = FakeLinear(
            members=[{"id": "44444444-4444-4444-8444-444444444444", "email": "owner@example.com", "app": False}]
        )
        with self.assertRaisesRegex(guard.GuardError, "missing boolean `active` or `app`"):
            guard.create_issue(valid_draft(), team_key="ENG", transport=fake_missing, workspace_slug="example-org")

    def test_unconfirmed_or_string_success_mutation_fails_closed(self) -> None:
        fake_false = FakeLinear(create_result={"success": False, "issue": None})
        with self.assertRaisesRegex(guard.GuardError, "did not return a confirmed issue"):
            guard.create_issue(valid_draft(), team_key="ENG", transport=fake_false, workspace_slug="example-org")

        fake_str = FakeLinear(
            create_result={"success": "false", "issue": {"id": "i1", "identifier": "ENG-4500", "url": "https://linear.app/x"}}
        )
        with self.assertRaisesRegex(guard.GuardError, "did not return a confirmed issue"):
            guard.create_issue(valid_draft(), team_key="ENG", transport=fake_str, workspace_slug="example-org")

        fake_incomplete = FakeLinear(
            create_result={"success": True, "issue": {"identifier": "ENG-4500"}}
        )
        with self.assertRaisesRegex(guard.GuardError, "did not return a confirmed issue"):
            guard.create_issue(valid_draft(), team_key="ENG", transport=fake_incomplete, workspace_slug="example-org")

        fake_bad_state = FakeLinear(
            states=[
                {"id": "st-triage", "name": "Triage", "type": "triage"},
                {"id": "st-bad", "name": "Broken"},
            ]
        )
        with self.assertRaisesRegex(guard.GuardError, "missing required `type`"):
            guard.create_issue(
                valid_draft(owner="Triage", estimate=0),
                team_key="ENG",
                transport=fake_bad_state,
                workspace_slug="example-org",
            )

        fake_bad_proj = FakeLinear(
            projects=[
                FakeLinear().projects[0],
                {"id": "proj-bad", "slugId": "broken"},
            ]
        )
        with self.assertRaisesRegex(guard.GuardError, "missing required `name` or `slugId`"):
            guard.create_issue(valid_draft(), team_key="ENG", transport=fake_bad_proj, workspace_slug="example-org")

        fake_bad_team = FakeLinear(
            teams=[
                {"id": "team-eng", "key": "ENG", "name": "Engineering"},
                {"id": "team-broken"},
            ]
        )
        with self.assertRaisesRegex(guard.GuardError, "missing required string `key`"):
            guard.create_issue(valid_draft(), team_key="ENG", transport=fake_bad_team, workspace_slug="example-org")

        fake_bad_status = FakeLinear(
            projects=[{
                "id": "proj-1",
                "name": "Workspace Governance",
                "slugId": "workspace-governance",
                "archivedAt": None,
                "status": {"type": False},
                "state": "started",
                "initiatives": {"nodes": []},
            }]
        )
        with self.assertRaisesRegex(guard.GuardError, "malformed `status` field"):
            guard.create_issue(valid_draft(), team_key="ENG", transport=fake_bad_status, workspace_slug="example-org")


class HttpEnvelopeTests(unittest.TestCase):
    def test_malformed_errors_object_fails_closed(self) -> None:
        import unittest.mock as mock

        class _Resp:
            def __enter__(self) -> "_Resp":
                return self
            def __exit__(self, *_: Any) -> None:
                return None
            def read(self) -> bytes:
                return json.dumps({"data": {"ok": True}, "errors": {}}).encode("utf-8")

        transport = guard.make_http_transport("test-key")
        with mock.patch("urllib.request.urlopen", return_value=_Resp()):
            with self.assertRaisesRegex(guard.GuardError, "malformed `errors` field"):
                transport("query { viewer { id } }", {})

        class _NullErrResp:
            def __enter__(self) -> "_NullErrResp":
                return self
            def __exit__(self, *_: Any) -> None:
                return None
            def read(self) -> bytes:
                return json.dumps({"data": {"ok": True}, "errors": None}).encode("utf-8")

        with mock.patch("urllib.request.urlopen", return_value=_NullErrResp()):
            with self.assertRaisesRegex(guard.GuardError, "malformed `errors` field"):
                transport("query { viewer { id } }", {})


class CliTests(unittest.TestCase):
    def test_cli_whitespace_initiative_env_rejected(self) -> None:
        import os
        import unittest.mock as mock

        with tempfile.TemporaryDirectory() as tmp:
            good_path = Path(tmp) / "good.json"
            good_path.write_text(json.dumps(valid_draft()), encoding="utf-8")
            out, err = io.StringIO(), io.StringIO()
            clean_env = {k: v for k, v in os.environ.items() if not k.startswith("LINEAR_")}
            clean_env["LINEAR_INITIATIVE_SLUG"] = "   "
            with mock.patch.dict(os.environ, clean_env, clear=True):
                with redirect_stdout(out), redirect_stderr(err):
                    code = guard.main([
                        "create", str(good_path), "--team", "ENG", "--workspace", "example-org"
                    ])
            self.assertEqual(code, 1)
            self.assertIn("Empty `LINEAR_INITIATIVE_SLUG`", err.getvalue())


    def test_cli_empty_catalog_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            good_path = Path(tmp) / "good.json"
            good_path.write_text(json.dumps(valid_draft()), encoding="utf-8")
            out, err = io.StringIO(), io.StringIO()
            with redirect_stdout(out), redirect_stderr(err):
                code = guard.main(["validate", str(good_path), "--catalog", ""])
            self.assertEqual(code, 1)
            self.assertIn("Empty `--catalog`", err.getvalue())

    def test_cli_blank_initiative_override_rejected(self) -> None:
        import os
        import unittest.mock as mock

        with tempfile.TemporaryDirectory() as tmp:
            good_path = Path(tmp) / "good.json"
            good_path.write_text(json.dumps(valid_draft()), encoding="utf-8")
            out, err = io.StringIO(), io.StringIO()
            clean_env = {k: v for k, v in os.environ.items() if not k.startswith("LINEAR_")}
            with mock.patch.dict(os.environ, clean_env, clear=True):
                with redirect_stdout(out), redirect_stderr(err):
                    code = guard.main([
                        "create", str(good_path), "--team", "ENG", "--workspace", "example-org", "--initiative", ""
                    ])
            self.assertEqual(code, 1)
            self.assertIn("Empty `--initiative`", err.getvalue())


    def test_cli_validate_passes_and_fails(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            good_path = Path(tmp) / "good.json"
            bad_path = Path(tmp) / "bad.json"
            good_path.write_text(json.dumps(valid_draft()), encoding="utf-8")
            bad_path.write_text(json.dumps(valid_draft(owner="")), encoding="utf-8")

            out, err = io.StringIO(), io.StringIO()
            with redirect_stdout(out), redirect_stderr(err):
                code = guard.main(["validate", str(good_path)])
            self.assertEqual(code, 0, err.getvalue())
            self.assertTrue(json.loads(out.getvalue())["ok"])

            out, err = io.StringIO(), io.StringIO()
            with redirect_stdout(out), redirect_stderr(err):
                code = guard.main(["validate", str(bad_path)])
            self.assertEqual(code, 1)
            self.assertIn("Missing accountability", err.getvalue())


if __name__ == "__main__":
    unittest.main()
