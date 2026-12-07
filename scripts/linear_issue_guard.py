#!/usr/bin/env -S python3 -I
"""linear_issue_guard.py — Guarded Linear issue creation & contract validator (Tickets P3).

Enforces the bstack P3 Linear issue-creation contract before any ticket reaches Linear:
  1. Actionable content: title (>=4 distinct words), brief (>=8 distinct words),
     verify (>=5 distinct words), zero placeholder tokens (TBD/TODO/placeholder/lorem ipsum).
  2. Active scope binding: an explicit `project` OR a verified `parent` issue.
  3. Explicit accountability (Linear AIG): an active human `owner` (email/UUID) OR
     the literal "Triage" (routed to the team's verified triage workflow state).
  4. Strict taxonomy: >=1 non-empty label; non-negative integer estimate.
  5. Live GraphQL guard (`create`): paginated team catalog dedup (exact + Jaccard >=0.75,
     including archived issues), cursor-loop / incomplete-catalog fail-closed checks,
     live active non-archived project verification, exact unambiguous label resolution,
     active user vs verified triage state routing, and mutation confirmation.
  6. MCP payload guard (`check-mcp`): validates a `save_issue` MCP tool payload against
     the same actionable content, accountability, scope, and taxonomy invariants.

Stdlib-only. Supports injectable transport for hermetic fixture testing.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Callable, Mapping

LINEAR_GRAPHQL_URL = "https://api.linear.app/graphql"
DEFAULT_TIMEOUT_SECONDS = 30.0
SIMILARITY_THRESHOLD = 0.75
ACTIVE_PROJECT_STATE_TYPES = frozenset({"planned", "started"})

MIN_TITLE_WORDS = 4
MIN_BRIEF_WORDS = 8
MIN_VERIFY_WORDS = 5

WORD_RE = re.compile(r"[A-Za-z0-9]+")
PLACEHOLDER_RE = re.compile(r"\b(?:tbd|todo|placeholder|lorem ipsum)\b", re.IGNORECASE)
ISSUE_ID_RE = re.compile(r"^[A-Z][A-Z0-9]{1,9}-[1-9][0-9]*$")
UUID_RE = re.compile(
    r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$", re.IGNORECASE
)
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
SECTION_BRIEF_RE = re.compile(
    r"^##\s+Agent\s+brief\s*$(.*?)(?=^##\s+|\Z)", re.IGNORECASE | re.MULTILINE | re.DOTALL
)
SECTION_VERIFY_RE = re.compile(
    r"^##\s+Verify\s*$(.*?)(?=^##\s+|\Z)", re.IGNORECASE | re.MULTILINE | re.DOTALL
)

PAGE_INFO = "pageInfo { hasNextPage endCursor }"

Transport = Callable[[str, dict[str, Any]], dict[str, Any]]


class GuardError(ValueError):
    """Raised when a ticket draft or Linear catalog violates the P3 contract."""


def tokenize(value: str) -> list[str]:
    return [m.group(0).lower() for m in WORD_RE.finditer(value)]


def check_actionable_text(value: Any, *, field: str, minimum_words: int) -> str:
    if not isinstance(value, str) or not value.strip():
        raise GuardError(
            f"Missing actionable ticket content: `{field}` must be a non-empty string."
        )
    cleaned = value.strip()
    if PLACEHOLDER_RE.search(cleaned):
        raise GuardError(
            f"Placeholder text rejected in `{field}`: replace TBD/TODO/placeholder with concrete content."
        )
    distinct = set(tokenize(cleaned))
    if len(distinct) < minimum_words:
        raise GuardError(
            f"Insufficient detail in `{field}`: need at least {minimum_words} distinct words "
            f"(got {len(distinct)})."
        )
    return cleaned


def title_similarity(left: str, right: str) -> float:
    a = set(tokenize(left))
    b = set(tokenize(right))
    if not a and not b:
        return 1.0
    union = len(a | b)
    if union == 0:
        return 0.0
    return len(a & b) / union


def is_near_duplicate(left: str, right: str, *, threshold: float = SIMILARITY_THRESHOLD) -> bool:
    return title_similarity(left, right) >= threshold


def find_duplicate_issue(
    title: str,
    issues: list[Mapping[str, Any]],
    *,
    threshold: float = SIMILARITY_THRESHOLD,
) -> Mapping[str, Any] | None:
    norm_title = " ".join(tokenize(title))
    for issue in issues:
        other = str(issue.get("title") or "")
        if " ".join(tokenize(other)) == norm_title or is_near_duplicate(
            title, other, threshold=threshold
        ):
            return issue
    return None


def render_description(brief: str, verify: str, invariants: list[str] | None = None) -> str:
    nl = chr(10)
    sections = [
        f"## Agent brief{nl}{brief}",
        f"## Verify{nl}{verify}",
    ]
    if invariants:
        bullet_list = nl.join(f"- {item}" for item in invariants)
        sections.append(f"## Invariants{nl}{bullet_list}")
    return (nl * 2).join(sections)


def _validate_string_list(value: Any, *, field: str, require_non_empty: bool) -> list[str]:
    if value is None and not require_non_empty:
        return []
    if not isinstance(value, list):
        raise GuardError(f"`{field}` must be a JSON array of strings.")
    cleaned: list[str] = []
    seen: set[str] = set()
    for item in value:
        if not isinstance(item, str) or not item.strip():
            raise GuardError(f"`{field}` entries must be non-empty strings.")
        trimmed = item.strip()
        key = trimmed.lower()
        if key not in seen:
            seen.add(key)
            cleaned.append(trimmed)
    if require_non_empty and not cleaned:
        raise GuardError(f"`{field}` must include at least one verified label.")
    return cleaned


def validate_draft(draft: Any) -> dict[str, Any]:
    """Validate a local draft JSON object against the P3 issue creation contract."""
    if not isinstance(draft, Mapping):
        raise GuardError("Draft must be a JSON object.")

    title = check_actionable_text(draft.get("title"), field="title", minimum_words=MIN_TITLE_WORDS)
    brief = check_actionable_text(draft.get("brief"), field="brief", minimum_words=MIN_BRIEF_WORDS)
    verify = check_actionable_text(
        draft.get("verify"), field="verify", minimum_words=MIN_VERIFY_WORDS
    )

    project_raw = draft.get("project")
    parent_raw = draft.get("parent")
    project = project_raw.strip() if isinstance(project_raw, str) and project_raw.strip() else None
    parent = parent_raw.strip() if isinstance(parent_raw, str) and parent_raw.strip() else None

    if not project and not parent:
        raise GuardError(
            "Missing scope binding: provide an active `project` or a verified `parent` issue identifier."
        )
    if parent and not ISSUE_ID_RE.match(parent):
        raise GuardError(
            f"Invalid `parent` identifier `{parent}`: expected Linear key like ENG-1234."
        )

    owner_raw = draft.get("owner")
    if not isinstance(owner_raw, str) or not owner_raw.strip():
        raise GuardError(
            "Missing accountability: set `owner` to an active human assignee (email/UUID) "
            'or the literal "Triage".'
        )
    owner = owner_raw.strip()
    if owner != "Triage" and not (EMAIL_RE.match(owner) or UUID_RE.match(owner)):
        raise GuardError(
            f"Invalid `owner` `{owner}`: must be an email address, Linear user UUID, or literal 'Triage'."
        )

    labels = _validate_string_list(draft.get("labels"), field="labels", require_non_empty=True)
    invariants = _validate_string_list(
        draft.get("invariants"), field="invariants", require_non_empty=False
    )

    estimate = draft.get("estimate")
    if isinstance(estimate, bool) or not isinstance(estimate, int) or estimate < 0:
        raise GuardError("Invalid `estimate`: must be a non-negative integer.")
    if estimate == 0 and owner != "Triage":
        raise GuardError(
            "Estimate `0` is allowed only for explicit `Triage` intake; assigned issues need a positive estimate."
        )

    priority = draft.get("priority")
    if priority is not None:
        if isinstance(priority, bool) or not isinstance(priority, int) or priority not in range(0, 5):
            raise GuardError("Invalid `priority`: expected integer 0..4 (Linear priority scale).")

    return {
        "title": title,
        "brief": brief,
        "verify": verify,
        "description": render_description(brief, verify, invariants),
        "project": project,
        "parent": parent,
        "owner": owner,
        "labels": labels,
        "invariants": invariants,
        "estimate": estimate,
        "priority": priority,
    }


def validate_mcp_save_issue_payload(payload: Any) -> dict[str, Any]:
    """Validate a raw Linear MCP `save_issue` argument payload (creation path).

    Updates (payloads containing an `id`) are allowed through with minimal checks
    because editing state/links on an existing issue is not new-issue creation.
    """
    if not isinstance(payload, Mapping):
        raise GuardError("MCP save_issue payload must be a JSON object.")

    # Existing issue updates are not subject to the new-issue creation gate.
    if isinstance(payload.get("id"), str) and payload["id"].strip():
        return {"mode": "update", "id": payload["id"].strip()}

    title = check_actionable_text(
        payload.get("title"), field="title", minimum_words=MIN_TITLE_WORDS
    )
    description = payload.get("description")
    if not isinstance(description, str) or not description.strip():
        raise GuardError(
            "Missing `description`: new Linear issues must include `## Agent brief` and `## Verify` sections."
        )

    brief_match = SECTION_BRIEF_RE.search(description)
    verify_match = SECTION_VERIFY_RE.search(description)
    if not brief_match:
        raise GuardError(
            "Missing `## Agent brief` section in `description`: state the expected change and why it is needed."
        )
    if not verify_match:
        raise GuardError(
            "Missing `## Verify` section in `description`: state an executable check and expected result."
        )

    brief = check_actionable_text(
        brief_match.group(1), field="description.## Agent brief", minimum_words=MIN_BRIEF_WORDS
    )
    verify = check_actionable_text(
        verify_match.group(1), field="description.## Verify", minimum_words=MIN_VERIFY_WORDS
    )

    project = payload.get("project") or payload.get("projectId")
    parent = payload.get("parentId") or payload.get("parent")
    has_project = isinstance(project, str) and bool(project.strip())
    has_parent = isinstance(parent, str) and bool(parent.strip())
    if not has_project and not has_parent:
        raise GuardError(
            "Missing scope binding: specify an active `project` or a verified `parentId`."
        )

    assignee = payload.get("assignee") or payload.get("assigneeId")
    state = payload.get("state") or payload.get("stateId")
    has_assignee = isinstance(assignee, str) and bool(assignee.strip())
    is_triage_state = isinstance(state, str) and state.strip().lower() == "triage"
    if not has_assignee and not is_triage_state:
        raise GuardError(
            "Unassigned issue outside Triage: set an accountable human `assignee` "
            'or route explicitly to `state: "Triage"`.'
        )

    labels = _validate_string_list(
        payload.get("labels") if payload.get("labels") is not None else payload.get("labelIds"),
        field="labels",
        require_non_empty=True,
    )

    return {
        "mode": "create",
        "title": title,
        "brief": brief,
        "verify": verify,
        "project": project.strip() if has_project else None,
        "parent": parent.strip() if has_parent else None,
        "assignee": assignee.strip() if has_assignee else None,
        "state": state.strip() if isinstance(state, str) and state.strip() else None,
        "labels": labels,
    }


def make_http_transport(api_key: str, *, timeout: float = DEFAULT_TIMEOUT_SECONDS) -> Transport:
    if not api_key.strip():
        raise GuardError("Missing LINEAR_API_KEY.")

    def _call(query: str, variables: dict[str, Any]) -> dict[str, Any]:
        body = json.dumps({"query": query, "variables": variables}).encode("utf-8")
        request = urllib.request.Request(
            LINEAR_GRAPHQL_URL,
            data=body,
            headers={
                "Authorization": api_key.strip(),
                "Content-Type": "application/json",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                raw = response.read().decode("utf-8")
        except urllib.error.HTTPError as exc:
            raise GuardError(f"Linear HTTP error {exc.code}: {exc.reason}") from exc
        except urllib.error.URLError as exc:
            raise GuardError(f"Linear network error: {exc.reason}") from exc

        payload = json.loads(raw)
        if payload.get("errors"):
            messages = "; ".join(str(err.get("message", err)) for err in payload["errors"])
            raise GuardError(f"Linear GraphQL error: {messages}")
        if not isinstance(payload.get("data"), dict):
            raise GuardError("Linear GraphQL returned no data object.")
        return payload["data"]

    return _call


def _paginate(
    transport: Transport,
    query: str,
    variables: dict[str, Any],
    extract: Callable[[dict[str, Any]], Mapping[str, Any] | None],
    *,
    catalog_name: str,
) -> list[dict[str, Any]]:
    nodes: list[dict[str, Any]] = []
    cursor: str | None = None
    seen_cursors: set[str] = set()

    while True:
        page_vars = dict(variables)
        if cursor is not None:
            page_vars["after"] = cursor
        data = transport(query, page_vars)
        connection = extract(data)
        if not isinstance(connection, Mapping):
            raise GuardError(f"Incomplete Linear catalog ({catalog_name}): missing connection.")
        page_nodes = connection.get("nodes")
        if not isinstance(page_nodes, list):
            raise GuardError(f"Incomplete Linear catalog ({catalog_name}): missing nodes.")
        nodes.extend(page_nodes)

        page_info = connection.get("pageInfo") or {}
        if not page_info.get("hasNextPage"):
            return nodes
        next_cursor = page_info.get("endCursor")
        if not isinstance(next_cursor, str) or not next_cursor or next_cursor in seen_cursors:
            raise GuardError(
                f"Incomplete Linear catalog ({catalog_name}): broken pagination cursor."
            )
        seen_cursors.add(next_cursor)
        cursor = next_cursor


def _resolve_team(transport: Transport, team_key: str) -> dict[str, Any]:
    data = transport(
        "query($key: String!) { teams(filter: { key: { eq: $key } }) { nodes { id key name } } }",
        {"key": team_key},
    )
    teams = (data.get("teams") or {}).get("nodes") or []
    matches = [t for t in teams if t.get("key") == team_key]
    if len(matches) != 1:
        raise GuardError(f"Team `{team_key}` could not be uniquely resolved in Linear.")
    return matches[0]


def _resolve_project(
    transport: Transport,
    project_ref: str,
    *,
    initiative_slug: str | None = None,
) -> dict[str, Any]:
    query = (
        f"query($after: String) {{ projects(first: 100, after: $after) {{ "
        f"nodes {{ id name slugId archivedAt state status {{ type }} "
        f"initiatives {{ nodes {{ id slugId name }} }} }} {PAGE_INFO} }} }}"
    )
    projects = _paginate(
        transport,
        query,
        {},
        lambda d: d.get("projects"),
        catalog_name="projects",
    )
    needle = project_ref.strip().lower()
    matches = [
        p
        for p in projects
        if needle
        in {
            str(p.get("id") or "").lower(),
            str(p.get("slugId") or "").lower(),
            str(p.get("name") or "").lower(),
        }
    ]
    if len(matches) != 1:
        raise GuardError(
            f"Project `{project_ref}` must uniquely match an active Linear project (found {len(matches)})."
        )
    project = matches[0]
    if project.get("archivedAt"):
        raise GuardError(f"Project `{project_ref}` is archived.")
    status_type = str((project.get("status") or {}).get("type") or project.get("state") or "").lower()
    if status_type not in ACTIVE_PROJECT_STATE_TYPES:
        raise GuardError(
            f"Project `{project_ref}` is not active (status `{status_type}`; expected planned or started)."
        )
    if initiative_slug:
        inits = ((project.get("initiatives") or {}).get("nodes") or [])
        if not any(
            initiative_slug.lower()
            in {str(i.get("slugId") or "").lower(), str(i.get("name") or "").lower()}
            for i in inits
        ):
            raise GuardError(
                f"Project `{project_ref}` does not belong to required initiative `{initiative_slug}`."
            )
    return project


def _resolve_parent(
    transport: Transport,
    parent_identifier: str,
    *,
    team_id: str,
) -> dict[str, Any]:
    data = transport(
        "query($id: String!) { issue(id: $id) { id identifier archivedAt "
        "team { id key } project { id name slugId archivedAt state status { type } } } }",
        {"id": parent_identifier},
    )
    parent = data.get("issue")
    if not isinstance(parent, dict) or parent.get("archivedAt"):
        raise GuardError(f"Parent issue `{parent_identifier}` not found or archived.")
    if (parent.get("team") or {}).get("id") != team_id:
        raise GuardError(f"Parent issue `{parent_identifier}` belongs to a different team.")
    return parent


def _resolve_labels(
    transport: Transport,
    requested: list[str],
    *,
    team_id: str,
) -> list[str]:
    query = (
        f"query($after: String) {{ issueLabels(first: 250, after: $after) {{ "
        f"nodes {{ id name team {{ id }} }} {PAGE_INFO} }} }}"
    )
    all_labels = _paginate(
        transport,
        query,
        {},
        lambda d: d.get("issueLabels"),
        catalog_name="labels",
    )
    scoped = [
        lbl
        for lbl in all_labels
        if lbl.get("team") is None or (lbl.get("team") or {}).get("id") == team_id
    ]
    resolved_ids: list[str] = []
    for name in requested:
        matches = [lbl for lbl in scoped if str(lbl.get("name") or "").lower() == name.lower()]
        if len(matches) != 1:
            raise GuardError(
                f"Label `{name}` must match exactly one workspace/team label (found {len(matches)})."
            )
        resolved_ids.append(matches[0]["id"])
    return resolved_ids


def _resolve_owner_or_triage(
    transport: Transport,
    owner: str,
    *,
    team_id: str,
) -> dict[str, str]:
    if owner == "Triage":
        query = (
            f"query($teamId: ID!, $after: String) {{ workflowStates("
            f"filter: {{ team: {{ id: {{ eq: $teamId }} }} }}, first: 100, after: $after) {{ "
            f"nodes {{ id name type }} {PAGE_INFO} }} }}"
        )
        states = _paginate(
            transport,
            query,
            {"teamId": team_id},
            lambda d: d.get("workflowStates"),
            catalog_name="workflowStates",
        )
        triage_states = [s for s in states if str(s.get("type") or "").lower() == "triage"]
        if len(triage_states) != 1:
            raise GuardError(
                f"Team has {len(triage_states)} triage workflow states; expected exactly 1."
            )
        return {"stateId": triage_states[0]["id"]}

    query = (
        f"query($teamId: ID!, $after: String) {{ team(id: $teamId) {{ "
        f"members(first: 100, after: $after) {{ nodes {{ id email name active }} {PAGE_INFO} }} }} }}"
    )
    members = _paginate(
        transport,
        query,
        {"teamId": team_id},
        lambda d: (d.get("team") or {}).get("members"),
        catalog_name="members",
    )
    needle = owner.lower()
    matches = [
        m
        for m in members
        if m.get("active", True)
        and needle in {str(m.get("id") or "").lower(), str(m.get("email") or "").lower()}
    ]
    if len(matches) != 1:
        raise GuardError(
            f"Owner `{owner}` must uniquely match an active human team member (found {len(matches)})."
        )
    return {"assigneeId": matches[0]["id"]}


def create_issue(
    draft: Mapping[str, Any],
    *,
    team_key: str,
    transport: Transport,
    initiative_slug: str | None = None,
    similarity_threshold: float = SIMILARITY_THRESHOLD,
) -> dict[str, Any]:
    """Validate draft, verify live Linear catalog (dedup/project/labels/owner), and create issue."""
    clean = validate_draft(draft)
    team = _resolve_team(transport, team_key)
    team_id = team["id"]

    # 1. Paginated duplicate check across team catalog (including archived issues).
    issues_query = (
        f"query($teamId: ID!, $after: String) {{ team(id: $teamId) {{ "
        f"issues(first: 250, includeArchived: true, after: $after) {{ "
        f"nodes {{ id identifier title }} {PAGE_INFO} }} }} }}"
    )
    existing = _paginate(
        transport,
        issues_query,
        {"teamId": team_id},
        lambda d: (d.get("team") or {}).get("issues"),
        catalog_name="issues",
    )
    dup = find_duplicate_issue(clean["title"], existing, threshold=similarity_threshold)
    if dup is not None:
        raise GuardError(
            f"Potential duplicate of existing issue {dup.get('identifier')}: {dup.get('title')}"
        )

    # 2. Scope resolution (explicit active project or verified parent).
    parent_id: str | None = None
    project_id: str | None = None
    if clean["parent"]:
        parent = _resolve_parent(transport, clean["parent"], team_id=team_id)
        parent_id = parent["id"]
        if not clean["project"]:
            parent_proj = parent.get("project")
            if not isinstance(parent_proj, dict) or parent_proj.get("archivedAt"):
                raise GuardError(
                    f"Parent issue `{clean['parent']}` has no active project; specify `project` explicitly."
                )
            p_status = str(
                (parent_proj.get("status") or {}).get("type") or parent_proj.get("state") or ""
            ).lower()
            if p_status not in ACTIVE_PROJECT_STATE_TYPES:
                raise GuardError(
                    f"Parent issue `{clean['parent']}` project is not active (status `{p_status}`)."
                )
            project_id = parent_proj["id"]

    if clean["project"]:
        project = _resolve_project(transport, clean["project"], initiative_slug=initiative_slug)
        project_id = project["id"]

    # 3. Taxonomy & accountability resolution.
    label_ids = _resolve_labels(transport, clean["labels"], team_id=team_id)
    routing = _resolve_owner_or_triage(transport, clean["owner"], team_id=team_id)

    # 4. Issue creation mutation.
    issue_input: dict[str, Any] = {
        "teamId": team_id,
        "title": clean["title"],
        "description": clean["description"],
        "labelIds": label_ids,
        "estimate": clean["estimate"],
        **routing,
    }
    if project_id:
        issue_input["projectId"] = project_id
    if parent_id:
        issue_input["parentId"] = parent_id
    if clean["priority"] is not None:
        issue_input["priority"] = clean["priority"]

    result = transport(
        "mutation($input: IssueCreateInput!) { issueCreate(input: $input) { "
        "success issue { id identifier url title } } }",
        {"input": issue_input},
    )
    created = result.get("issueCreate") or {}
    issue = created.get("issue")
    if not created.get("success") or not isinstance(issue, dict) or not issue.get("identifier"):
        raise GuardError("Linear issueCreate mutation did not return a confirmed issue.")
    return issue


def _read_json_file(path: str) -> Any:
    raw = sys.stdin.read() if path == "-" else Path(path).read_text(encoding="utf-8")
    try:
        return json.loads(raw)
    except json.JSONDecodeError as exc:
        raise GuardError(f"Invalid JSON input: {exc}") from exc


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="bstack ticket",
        description="Guarded Linear issue creation validator and CLI (Tickets P3).",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_val = sub.add_parser("validate", help="Validate a local issue draft JSON file.")
    p_val.add_argument("draft", help="Path to draft JSON file (or '-' for stdin).")
    p_val.add_argument(
        "--catalog",
        help="Optional JSON file of existing [{identifier, title}] issues for offline dedup check.",
    )

    p_mcp = sub.add_parser(
        "check-mcp", help="Validate a Linear MCP save_issue payload JSON file."
    )
    p_mcp.add_argument("payload", help="Path to MCP payload JSON file (or '-' for stdin).")

    p_create = sub.add_parser(
        "create", help="Validate against live Linear catalog and create the issue."
    )
    p_create.add_argument("draft", help="Path to draft JSON file (or '-' for stdin).")
    p_create.add_argument(
        "--team",
        default=os.environ.get("LINEAR_TEAM_KEY"),
        help="Linear team key (required unless $LINEAR_TEAM_KEY is set).",
    )
    p_create.add_argument(
        "--initiative",
        default=os.environ.get("LINEAR_INITIATIVE_SLUG") or None,
        help="Optional initiative slugId/name that the target project must belong to.",
    )

    args = parser.parse_args(argv)
    try:
        if args.command == "validate":
            draft = _read_json_file(args.draft)
            clean = validate_draft(draft)
            if args.catalog:
                catalog = _read_json_file(args.catalog)
                if not isinstance(catalog, list):
                    raise GuardError("Catalog file must be a JSON array of issue objects.")
                dup = find_duplicate_issue(clean["title"], catalog)
                if dup is not None:
                    raise GuardError(
                        f"Potential duplicate of existing issue {dup.get('identifier')}: {dup.get('title')}"
                    )
            print(json.dumps({"ok": True, "draft": clean}, indent=2))
            return 0

        if args.command == "check-mcp":
            payload = _read_json_file(args.payload)
            result = validate_mcp_save_issue_payload(payload)
            print(json.dumps({"ok": True, "payload": result}, indent=2))
            return 0

        if args.command == "create":
            if not args.team:
                raise GuardError("Missing team key: pass --team <KEY> or set $LINEAR_TEAM_KEY.")
            draft = _read_json_file(args.draft)
            transport = make_http_transport(os.environ.get("LINEAR_API_KEY", ""))
            issue = create_issue(
                draft,
                team_key=args.team,
                transport=transport,
                initiative_slug=args.initiative,
            )
            print(json.dumps({"ok": True, "issue": issue}, indent=2))
            return 0
    except (GuardError, OSError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
