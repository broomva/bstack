#!/usr/bin/env -S python3 -I
"""linear_issue_guard.py — Guarded Linear issue creation & contract validator (Tickets P3).

Enforces the bstack P3 Linear issue-creation contract before any ticket reaches Linear:
  1. Actionable content: title (>=4 distinct words), brief (>=8 distinct words),
     verify (>=5 distinct words), zero stub/placeholder markers (TBD, lorem ipsum,
     TODO:/<TODO>/[TODO], FIXME, XXX, <placeholder>/[placeholder]).
  2. Active scope binding: an explicit `project` OR a verified `parent` issue.
  3. Explicit accountability (Linear AIG): an active human `owner` (email/UUID,
     `active === true` and `app === false`) OR the literal "Triage" (routed to the
     team's verified triage workflow state).
  4. Strict taxonomy: >=1 non-empty label; non-negative integer estimate.
  5. Live GraphQL guard (`create`): required target pinning via `--workspace`
     (`$LINEAR_WORKSPACE_SLUG`) and/or `--team-id` (`$LINEAR_TEAM_ID`),
     paginated team catalog dedup (exact + Jaccard >=0.75, including archived
     issues) with strict fail-closed pagination and entry schema checks, live
     active non-archived project + `--initiative` verification (both direct and
     parent-inherited), exact unambiguous label resolution, active human vs
     verified triage state routing, and strict mutation confirmation (`success`
     plus `id`, `identifier`, and `url`).
  6. Offline MCP payload preflight (`check-mcp`): validates a `save_issue` MCP tool
     payload's offline schema (team, actionable title/brief/verify, project/parent,
     accountable assignee email/UUID/`me` or state=Triage, non-empty labels) and
     explicitly reports `"scope": "offline_schema_only"` (live catalog dedup and
     remote reference checks still occur at Linear/MCP execution time).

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

WORD_RE = re.compile(r"[^\W_]+", re.UNICODE)
# Unambiguous stub markers only; avoids false positives on Linear's "Todo" state or UI "placeholder".
PLACEHOLDER_RE = re.compile(
    r"(?:\b(?:tbd|fixme|xxx|lorem\s+ipsum)\b"
    r"|(?:\[|<)\s*(?:todo|placeholder|tbd)\s*(?:\]|>)"
    r"|\btodo\s*:)",
    re.IGNORECASE,
)
ISSUE_ID_RE = re.compile(r"^[A-Z][A-Z0-9]{1,9}-[1-9][0-9]*$")
UUID_RE = re.compile(
    r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$", re.IGNORECASE
)
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
HEADING_H1_RE = re.compile(r"^#[ \t]+(.+?)(?:[ \t]+#+)?[ \t]*$")
HEADING_H2_RE = re.compile(r"^##[ \t]+(.+?)(?:[ \t]+#+)?[ \t]*$")
SETEXT_H1_UNDERLINE_RE = re.compile(r"^=+\s*$")
RAW_HTML_OPEN_RE = re.compile(r"^ {0,3}<(pre|script|style|textarea)(?:[\s>/]|$)", re.IGNORECASE)
OPEN_FENCE_RE = re.compile(r"^ {0,3}(`{3,}|~{3,})(.*)$")
CLOSE_FENCE_RE = re.compile(r"^ {0,3}(`{3,}|~{3,})[ \t]*$")
def _strip_html_comments_outside_fences(markdown: str) -> str:
    """Remove HTML comments outside CommonMark fenced code blocks in a single pass.

    Fences inside HTML comments are ignored (comment text is not parsed as Markdown);
    HTML comment markers inside fenced code blocks are preserved literally.
    Both unclosed fenced code blocks and unclosed HTML comments fail closed.
    """
    out_lines: list[str] = []
    in_fence_char: str | None = None
    in_fence_len = 0
    in_comment = False

    for line in markdown.splitlines():
        if in_fence_char is not None:
            out_lines.append(line)
            closed = CLOSE_FENCE_RE.match(line)
            if closed:
                marker = closed.group(1)
                if marker[0] == in_fence_char and len(marker) >= in_fence_len:
                    in_fence_char = None
                    in_fence_len = 0
            continue

        if not in_comment:
            opened = OPEN_FENCE_RE.match(line)
            if opened:
                marker, info = opened.group(1), opened.group(2)
                if marker[0] != "`" or "`" not in info:
                    in_fence_char = marker[0]
                    in_fence_len = len(marker)
                    out_lines.append(line)
                    continue

        pos = 0
        kept: list[str] = []
        n = len(line)
        while pos < n:
            if in_comment:
                end = line.find("-->", pos)
                if end == -1:
                    pos = n
                else:
                    in_comment = False
                    pos = end + 3
            elif line[pos] == "`":
                # Skip inline code span so literal `<!--` inside backticks is not treated as an HTML comment.
                tick_end = pos
                while tick_end < n and line[tick_end] == "`":
                    tick_end += 1
                ticks = line[pos:tick_end]
                close = line.find(ticks, tick_end)
                if close != -1:
                    kept.append(line[pos : close + len(ticks)])
                    pos = close + len(ticks)
                else:
                    kept.append(ticks)
                    pos = tick_end
            elif line.startswith("<!--", pos):
                in_comment = True
                pos += 4
            else:
                kept.append(line[pos])
                pos += 1
        out_lines.append("".join(kept))

    if in_fence_char is not None:
        raise GuardError("Invalid markdown structure: unclosed fenced code block.")
    if in_comment:
        raise GuardError("Invalid markdown structure: unclosed HTML comment.")
    return "\n".join(out_lines)


def _extract_h2_sections(markdown: str) -> dict[str, str]:
    """Extract visible top-level `## <Heading>` sections (ignoring HTML comments and fenced code blocks)."""
    visible = _strip_html_comments_outside_fences(markdown)
    sections: dict[str, list[str]] = {}
    current: str | None = None
    in_fence_char: str | None = None
    in_fence_len = 0
    in_raw_html_tag: str | None = None

    for line in visible.splitlines():
        if in_raw_html_tag is not None:
            if current is not None:
                sections[current].append(line)
            if f"</{in_raw_html_tag}>" in line.lower():
                in_raw_html_tag = None
            continue

        if in_fence_char is None:
            raw_open = RAW_HTML_OPEN_RE.match(line)
            if raw_open:
                tag = raw_open.group(1).lower()
                if current is not None:
                    sections[current].append(line)
                if f"</{tag}>" not in line.lower():
                    in_raw_html_tag = tag
                continue
            opened = OPEN_FENCE_RE.match(line)
            if opened:
                marker, info = opened.group(1), opened.group(2)
                if marker[0] != "`" or "`" not in info:
                    in_fence_char = marker[0]
                    in_fence_len = len(marker)
                    continue
        else:
            closed = CLOSE_FENCE_RE.match(line)
            if closed:
                marker = closed.group(1)
                if marker[0] == in_fence_char and len(marker) >= in_fence_len:
                    in_fence_char = None
                    in_fence_len = 0
                    continue
            if current is not None:
                sections[current].append(line)
            continue

        if in_fence_char is None:
            if HEADING_H1_RE.match(line):
                current = None
                continue
            # Setext H1 underline (`===`) turns the immediately preceding non-empty line into an H1 heading,
            # closing the active `##` section (and removing that heading line from the prior section).
            if SETEXT_H1_UNDERLINE_RE.match(line) and current is not None and sections[current] and sections[current][-1].strip():
                sections[current].pop()
                current = None
                continue
            heading = HEADING_H2_RE.match(line)
            if heading:
                key = " ".join(heading.group(1).lower().split())
                current = key
                sections.setdefault(key, [])
                continue

        if current is not None:
            sections[current].append(line)

    if in_fence_char is not None:
        raise GuardError("Invalid markdown structure: unclosed fenced code block.")
    return {k: "\n".join(v).strip() for k, v in sections.items()}


def _require_non_empty_id(obj: Mapping[str, Any], *, label: str) -> str:
    raw = obj.get("id")
    if not isinstance(raw, str) or not raw.strip():
        raise GuardError(f"{label} is missing a valid Linear ID.")
    return raw.strip()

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
            f"Placeholder text rejected in `{field}`: replace stub markers (TBD/TODO:/FIXME/<placeholder>) with concrete content."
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
    for idx, issue in enumerate(issues):
        if not isinstance(issue, Mapping):
            raise GuardError(
                f"Incomplete Linear catalog (issues): entry {idx} is not an object."
            )
        other = issue.get("title")
        if not isinstance(other, str) or not other.strip():
            raise GuardError(
                f"Incomplete Linear catalog (issues): entry {issue.get('identifier') or idx} is missing a title."
            )
        if " ".join(tokenize(other)) == norm_title or is_near_duplicate(
            title, other, threshold=threshold
        ):
            return issue
    return None


def render_description(brief: str, verify: str, invariants: list[str] | None = None) -> str:
    nl = "\n"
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
    if project_raw is not None:
        if not isinstance(project_raw, str) or not project_raw.strip():
            raise GuardError("Invalid `project`: must be a non-empty string when provided.")
        project: str | None = project_raw.strip()
    else:
        project = None

    parent_raw = draft.get("parent")
    if parent_raw is not None:
        if not isinstance(parent_raw, str) or not parent_raw.strip():
            raise GuardError("Invalid `parent`: must be a non-empty Linear issue key when provided.")
        parent: str | None = parent_raw.strip()
    else:
        parent = None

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

    description = render_description(brief, verify, invariants)
    sections = _extract_h2_sections(description)
    if "agent brief" not in sections or "verify" not in sections:
        raise GuardError(
            "Invalid markdown structure: required `## Agent brief` or `## Verify` heading missing from visible rendered description."
        )
    if invariants and "invariants" not in sections:
        raise GuardError(
            "Invalid markdown structure: `## Invariants` heading missing from visible rendered description."
        )
    check_actionable_text(
        sections["agent brief"], field="rendered.## Agent brief", minimum_words=MIN_BRIEF_WORDS
    )
    check_actionable_text(
        sections["verify"], field="rendered.## Verify", minimum_words=MIN_VERIFY_WORDS
    )

    return {
        "title": title,
        "brief": brief,
        "verify": verify,
        "description": description,
        "project": project,
        "parent": parent,
        "owner": owner,
        "labels": labels,
        "invariants": invariants,
        "estimate": estimate,
        "priority": priority,
    }


def validate_mcp_save_issue_payload(payload: Any) -> dict[str, Any]:
    """Offline schema preflight for a Linear MCP `save_issue` argument payload.

    Validates local invariants (team, actionable title/brief/verify, project/parent,
    accountable assignee email/UUID/`me` or state=Triage, non-empty labels). Existing
    issue updates (payloads containing `id`) pass through with mode="update".
    """
    if not isinstance(payload, Mapping):
        raise GuardError("MCP save_issue payload must be a JSON object.")

    if "id" in payload and payload["id"] is not None:
        raw_id = payload["id"]
        if not isinstance(raw_id, str) or not raw_id.strip():
            raise GuardError(
                f"Invalid `id` `{raw_id!r}`: must be a non-empty string when updating an existing issue."
            )
        return {"mode": "update", "scope": "offline_schema_only", "id": raw_id.strip()}

    def _resolve_alias_str(primary: str, alt: str) -> str | None:
        vals: list[str] = []
        for k in (primary, alt):
            if k in payload and payload.get(k) is not None:
                v = payload.get(k)
                if not isinstance(v, str) or not v.strip():
                    raise GuardError(
                        f"Invalid `{k}` `{v!r}`: must be a non-empty string when provided."
                    )
                vals.append(v.strip())
        if len(vals) > 1 and vals[0].lower() != vals[1].lower():
            raise GuardError(
                f"Conflicting `{primary}` (`{vals[0]}`) and `{alt}` (`{vals[1]}`) values."
            )
        return vals[0] if vals else None

    team = _resolve_alias_str("team", "teamId")
    if not team:
        raise GuardError("Missing `team` (or `teamId`): target team must be declared explicitly.")

    title = check_actionable_text(
        payload.get("title"), field="title", minimum_words=MIN_TITLE_WORDS
    )
    description = payload.get("description")
    if not isinstance(description, str) or not description.strip():
        raise GuardError(
            "Missing `description`: new Linear issues must include `## Agent brief` and `## Verify` sections."
        )

    sections = _extract_h2_sections(description)
    if "agent brief" not in sections:
        raise GuardError(
            "Missing `## Agent brief` section in `description`: state the expected change and why it is needed."
        )
    if "verify" not in sections:
        raise GuardError(
            "Missing `## Verify` section in `description`: state an executable check and expected result."
        )

    brief = check_actionable_text(
        sections["agent brief"], field="description.## Agent brief", minimum_words=MIN_BRIEF_WORDS
    )
    verify = check_actionable_text(
        sections["verify"], field="description.## Verify", minimum_words=MIN_VERIFY_WORDS
    )

    project = _resolve_alias_str("project", "projectId")
    parent = _resolve_alias_str("parentId", "parent")

    has_project = project is not None
    has_parent = parent is not None
    if not has_project and not has_parent:
        raise GuardError(
            "Missing scope binding: specify an active `project` or a verified `parentId`."
        )

    assignee = _resolve_alias_str("assignee", "assigneeId")
    state = _resolve_alias_str("state", "stateId")
    is_triage_state = state is not None and state.lower() == "triage"

    if assignee is not None:
        if assignee.lower() != "me" and not (EMAIL_RE.match(assignee) or UUID_RE.match(assignee)):
            raise GuardError(
                f"Invalid `assignee` `{assignee}`: must be an email address, Linear user UUID, or 'me'."
            )
    elif not is_triage_state:
        raise GuardError(
            "Unassigned issue outside Triage: set an accountable human `assignee` "
            '(email/UUID/`me`) or route explicitly to `state: "Triage"`.'
        )

    label_lists: list[list[str]] = []
    for k in ("labels", "labelIds"):
        if k in payload and payload.get(k) is not None:
            label_lists.append(_validate_string_list(payload.get(k), field=k, require_non_empty=True))
    if not label_lists:
        raise GuardError(
            "Missing taxonomy: `labels` (or `labelIds`) must be a non-empty list of strings."
        )
    if len(label_lists) > 1 and {x.lower() for x in label_lists[0]} != {x.lower() for x in label_lists[1]}:
        raise GuardError("Conflicting `labels` and `labelIds` values.")
    labels = label_lists[0]

    return {
        "mode": "create",
        "scope": "offline_schema_only",
        "team": team,
        "title": title,
        "brief": brief,
        "verify": verify,
        "project": project.strip() if has_project else None,
        "parent": parent.strip() if has_parent else None,
        "assignee": assignee,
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
            detail = ""
            try:
                snippet = exc.read().decode("utf-8", errors="replace").strip()[:500]
                if snippet:
                    detail = f" — {snippet}"
            except Exception:
                pass
            raise GuardError(f"Linear HTTP error {exc.code}: {exc.reason}{detail}") from exc
        except urllib.error.URLError as exc:
            raise GuardError(f"Linear network error: {exc.reason}") from exc

        try:
            payload = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise GuardError(f"Linear GraphQL returned invalid JSON: {exc}") from exc
        if not isinstance(payload, Mapping):
            raise GuardError("Linear GraphQL returned a non-object envelope.")
        if "errors" in payload:
            errs = payload["errors"]
            if not isinstance(errs, list):
                raise GuardError(
                    f"Linear GraphQL returned malformed `errors` field: {errs!r}"
                )
            if len(errs) > 0:
                messages = "; ".join(
                    str(err.get("message", err)) if isinstance(err, Mapping) else str(err)
                    for err in errs
                )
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

        page_info = connection.get("pageInfo")
        if not isinstance(page_info, Mapping):
            raise GuardError(
                f"Incomplete Linear catalog ({catalog_name}): missing pageInfo."
            )
        has_next = page_info.get("hasNextPage")
        if not isinstance(has_next, bool):
            raise GuardError(
                f"Incomplete Linear catalog ({catalog_name}): non-boolean hasNextPage."
            )
        if "endCursor" not in page_info:
            raise GuardError(
                f"Incomplete Linear catalog ({catalog_name}): missing `pageInfo.endCursor`."
            )
        next_cursor = page_info["endCursor"]
        if next_cursor is not None and not isinstance(next_cursor, str):
            raise GuardError(
                f"Incomplete Linear catalog ({catalog_name}): invalid `pageInfo.endCursor`."
            )
        if not has_next:
            return nodes
        if not isinstance(next_cursor, str) or not next_cursor or next_cursor in seen_cursors:
            raise GuardError(
                f"Incomplete Linear catalog ({catalog_name}): broken pagination cursor."
            )
        seen_cursors.add(next_cursor)
        cursor = next_cursor


def _verify_workspace(transport: Transport, expected_workspace: str) -> dict[str, Any]:
    data = transport("query { organization { id urlKey name } }", {})
    org = data.get("organization")
    if not isinstance(org, Mapping):
        raise GuardError("Workspace verification failed: organization not returned by Linear.")
    org_id = _require_non_empty_id(org, label="Linear organization")
    url_key = org.get("urlKey")
    if not isinstance(url_key, str) or not url_key.strip():
        raise GuardError("Workspace verification failed: organization is missing string `urlKey`.")
    needle = expected_workspace.strip().lower()
    candidates = {org_id.lower(), url_key.strip().lower()}
    if needle not in candidates:
        raise GuardError(
            f"Workspace mismatch: API key belongs to `{url_key}` ({org_id}), "
            f"expected `{expected_workspace}`."
        )
    return dict(org)


def _resolve_team(
    transport: Transport,
    team_key: str,
    *,
    expected_team_id: str | None = None,
) -> dict[str, Any]:
    data = transport(
        "query($key: String!) { teams(filter: { key: { eq: $key } }) { nodes { id key name } } }",
        {"key": team_key},
    )
    teams_conn = data.get("teams")
    if not isinstance(teams_conn, Mapping) or not isinstance(teams_conn.get("nodes"), list):
        raise GuardError("Incomplete Linear catalog (teams): missing `teams.nodes` list.")
    teams = teams_conn["nodes"]
    matches = []
    for idx, t in enumerate(teams):
        if not isinstance(t, Mapping) or not isinstance(t.get("key"), str) or not t["key"].strip():
            raise GuardError(
                f"Incomplete Linear catalog (teams): entry {idx} is missing required string `key`."
            )
        if t["key"].strip() == team_key.strip():
            matches.append(t)
    if len(matches) != 1:
        raise GuardError(f"Team `{team_key}` could not be uniquely resolved in Linear.")
    team = dict(matches[0])
    team_id = _require_non_empty_id(team, label=f"Team `{team_key}`")
    if expected_team_id and team_id.lower() != expected_team_id.strip().lower():
        raise GuardError(
            f"Team ID mismatch for `{team_key}`: resolved `{team_id}`, "
            f"expected `{expected_team_id}`."
        )
    team["id"] = team_id
    return team


def _assert_project_active(
    project: Mapping[str, Any],
    *,
    label: str,
    initiative_slug: str | None = None,
) -> str:
    proj_id = _require_non_empty_id(project, label=f"Project `{label}`")
    if "archivedAt" not in project or project["archivedAt"] is not None:
        raise GuardError(f"Project `{label}` is archived or missing archive status.")
    if "status" in project and project["status"] is not None:
        status_obj = project["status"]
        if (
            not isinstance(status_obj, Mapping)
            or not isinstance(status_obj.get("type"), str)
            or not status_obj["type"].strip()
        ):
            raise GuardError(
                f"Project `{label}` has malformed `status` field: expected object with non-empty string `type`."
            )
        status_type = status_obj["type"].strip().lower()
    else:
        raw_state = project.get("state")
        if not isinstance(raw_state, str) or not raw_state.strip():
            raise GuardError(
                f"Project `{label}` is missing active status (`status.type` or legacy `state`)."
            )
        status_type = raw_state.strip().lower()
    if status_type not in ACTIVE_PROJECT_STATE_TYPES:
        raise GuardError(
            f"Project `{label}` is not active (status `{status_type}`; expected planned or started)."
        )
    if initiative_slug:
        inits_conn = project.get("initiatives")
        if not isinstance(inits_conn, Mapping) or not isinstance(inits_conn.get("nodes"), list):
            raise GuardError(
                f"Project `{label}` initiative membership could not be verified."
            )
        inits = inits_conn["nodes"]
        needle_init = initiative_slug.strip().lower()
        init_matched = False
        for idx, i in enumerate(inits):
            if not isinstance(i, Mapping):
                raise GuardError(
                    f"Incomplete Linear catalog (initiatives): entry {idx} is not an object."
                )
            i_id = _require_non_empty_id(i, label=f"Initiative {idx}")
            i_slug = i.get("slugId")
            i_name = i.get("name")
            if not isinstance(i_slug, str) or not i_slug.strip() or not isinstance(i_name, str) or not i_name.strip():
                raise GuardError(
                    f"Incomplete Linear catalog (initiatives): entry {idx} is missing string `slugId` or `name`."
                )
            if needle_init in {i_id.lower(), i_slug.strip().lower(), i_name.strip().lower()}:
                init_matched = True
        if not init_matched:
            raise GuardError(
                f"Project `{label}` does not belong to required initiative `{initiative_slug}`."
            )
    return proj_id.strip()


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
    matches = []
    for idx, p in enumerate(projects):
        if (
            not isinstance(p, Mapping)
            or not isinstance(p.get("name"), str)
            or not p["name"].strip()
            or not isinstance(p.get("slugId"), str)
            or not p["slugId"].strip()
        ):
            raise GuardError(
                f"Incomplete Linear catalog (projects): entry {idx} is missing required `name` or `slugId`."
            )
        p_id = p.get("id")
        if p_id is not None and (not isinstance(p_id, str) or not p_id.strip()):
            raise GuardError(
                f"Project `{p['name']}` is missing a valid Linear ID."
            )
        keys = {p["slugId"].strip().lower(), p["name"].strip().lower()}
        if isinstance(p_id, str):
            keys.add(p_id.strip().lower())
        if needle in keys:
            matches.append(p)
    if len(matches) != 1:
        raise GuardError(
            f"Project `{project_ref}` must uniquely match an active Linear project (found {len(matches)})."
        )
    project = dict(matches[0])
    _assert_project_active(project, label=project_ref, initiative_slug=initiative_slug)
    return project


def _resolve_parent(
    transport: Transport,
    parent_identifier: str,
    *,
    team_id: str,
) -> dict[str, Any]:
    data = transport(
        "query($id: String!) { issue(id: $id) { id identifier archivedAt "
        "team { id key } project { id name slugId archivedAt state status { type } "
        "initiatives { nodes { id slugId name } } } } }",
        {"id": parent_identifier},
    )
    parent = data.get("issue")
    if not isinstance(parent, dict):
        raise GuardError(f"Parent issue `{parent_identifier}` not found.")
    parent_id = _require_non_empty_id(parent, label=f"Parent issue `{parent_identifier}`")
    returned_key = parent.get("identifier")
    if not isinstance(returned_key, str) or returned_key.strip().upper() != parent_identifier.strip().upper():
        raise GuardError(
            f"Parent issue mismatch: requested `{parent_identifier}`, Linear returned `{returned_key!r}`."
        )
    if "archivedAt" not in parent or parent["archivedAt"] is not None:
        raise GuardError(f"Parent issue `{parent_identifier}` is archived or missing archive status.")
    parent_team = parent.get("team")
    if not isinstance(parent_team, Mapping) or parent_team.get("id") != team_id:
        raise GuardError(f"Parent issue `{parent_identifier}` belongs to a different team.")
    parent["id"] = parent_id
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
    scoped = []
    for idx, lbl in enumerate(all_labels):
        if (
            not isinstance(lbl, Mapping)
            or not isinstance(lbl.get("name"), str)
            or not lbl["name"].strip()
            or "team" not in lbl
        ):
            raise GuardError(
                f"Incomplete Linear catalog (labels): entry {idx} is missing required `name` or `team` scope."
            )
        team_obj = lbl["team"]
        if team_obj is None:
            scoped.append(lbl)
        elif isinstance(team_obj, Mapping):
            lbl_team_id = _require_non_empty_id(team_obj, label=f"Label `{lbl.get('name') or idx}` team")
            if lbl_team_id == team_id:
                scoped.append(lbl)
        else:
            raise GuardError(
                f"Incomplete Linear catalog (labels): entry {idx} has malformed `team` scope."
            )
    resolved_ids: list[str] = []
    for name in requested:
        matches = [lbl for lbl in scoped if lbl["name"].strip().lower() == name.lower()]
        if len(matches) != 1:
            raise GuardError(
                f"Label `{name}` must match exactly one workspace/team label (found {len(matches)})."
            )
        resolved_ids.append(_require_non_empty_id(matches[0], label=f"Label `{name}`"))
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
        triage_states = []
        for idx, s in enumerate(states):
            if not isinstance(s, Mapping) or not isinstance(s.get("type"), str) or not s["type"].strip():
                raise GuardError(
                    f"Incomplete Linear catalog (workflowStates): entry {idx} is missing required `type`."
                )
            if s["type"].strip().lower() == "triage":
                triage_states.append(s)
        if len(triage_states) != 1:
            raise GuardError(
                f"Team has {len(triage_states)} triage workflow states; expected exactly 1."
            )
        return {"stateId": _require_non_empty_id(triage_states[0], label="Triage workflow state")}

    # Linear schema: team(id: String!): Team!; User.active: Boolean!; User.app: Boolean!
    query = (
        f"query($teamId: String!, $after: String) {{ team(id: $teamId) {{ "
        f"members(first: 100, after: $after) {{ nodes {{ id email name active app }} {PAGE_INFO} }} }} }}"
    )
    members = _paginate(
        transport,
        query,
        {"teamId": team_id},
        lambda d: (d.get("team") or {}).get("members"),
        catalog_name="members",
    )
    needle = owner.lower()
    matches = []
    for idx, m in enumerate(members):
        if (
            not isinstance(m, Mapping)
            or not isinstance(m.get("active"), bool)
            or not isinstance(m.get("app"), bool)
        ):
            raise GuardError(
                f"Incomplete Linear catalog (members): entry {idx} is missing boolean `active` or `app`."
            )
        m_id = m.get("id")
        m_email = m.get("email")
        if m_id is not None and not isinstance(m_id, str):
            raise GuardError(f"Incomplete Linear catalog (members): entry {idx} has non-string `id`.")
        if m_email is not None and not isinstance(m_email, str):
            raise GuardError(f"Incomplete Linear catalog (members): entry {idx} has non-string `email`.")
        keys = set()
        if isinstance(m_id, str) and m_id.strip():
            keys.add(m_id.strip().lower())
        if isinstance(m_email, str) and m_email.strip():
            keys.add(m_email.strip().lower())
        if m["active"] is True and m["app"] is False and needle in keys:
            matches.append(m)
    if len(matches) != 1:
        raise GuardError(
            f"Owner `{owner}` must uniquely match an active human team member "
            f"(active=true, app=false; found {len(matches)})."
        )
    return {"assigneeId": _require_non_empty_id(matches[0], label=f"Owner `{owner}`")}


def create_issue(
    draft: Mapping[str, Any],
    *,
    team_key: str,
    transport: Transport,
    workspace_slug: str | None = None,
    team_id_pin: str | None = None,
    initiative_slug: str | None = None,
    similarity_threshold: float = SIMILARITY_THRESHOLD,
) -> dict[str, Any]:
    """Validate draft, verify live Linear catalog (workspace/dedup/project/labels/owner), and create issue."""
    clean = validate_draft(draft)

    ws_pin = workspace_slug.strip() if isinstance(workspace_slug, str) and workspace_slug.strip() else None
    tid_pin = team_id_pin.strip() if isinstance(team_id_pin, str) and team_id_pin.strip() else None
    if not ws_pin and not tid_pin:
        raise GuardError(
            "Missing target pin: pass --workspace ($LINEAR_WORKSPACE_SLUG) or --team-id ($LINEAR_TEAM_ID) to prevent cross-workspace writes."
        )

    if ws_pin:
        _verify_workspace(transport, ws_pin)

    team = _resolve_team(transport, team_key, expected_team_id=tid_pin)
    team_id = team["id"]

    # 1. Paginated duplicate check across team catalog (including archived issues).
    # Linear schema: team(id: String!): Team!
    issues_query = (
        f"query($teamId: String!, $after: String) {{ team(id: $teamId) {{ "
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

    # 2. Scope resolution (explicit active project or verified parent, honoring initiative_slug in both paths).
    parent_id: str | None = None
    project_id: str | None = None
    if clean["parent"]:
        parent = _resolve_parent(transport, clean["parent"], team_id=team_id)
        parent_id = parent["id"]
        if not clean["project"]:
            parent_proj = parent.get("project")
            if not isinstance(parent_proj, Mapping):
                raise GuardError(
                    f"Parent issue `{clean['parent']}` has no active project; specify `project` explicitly."
                )
            project_id = _assert_project_active(
                parent_proj,
                label=str(parent_proj.get("name") or parent_proj.get("id") or clean["parent"]),
                initiative_slug=initiative_slug,
            )

    if clean["project"]:
        project = _resolve_project(transport, clean["project"], initiative_slug=initiative_slug)
        project_id = str(project["id"]).strip()

    if not project_id:
        raise GuardError("Scope resolution failed: no verified active project ID resolved.")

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
    created = result.get("issueCreate")
    issue = created.get("issue") if isinstance(created, Mapping) else None
    if (
        not isinstance(created, Mapping)
        or created.get("success") is not True
        or not isinstance(issue, dict)
        or not isinstance(issue.get("id"), str)
        or not issue["id"].strip()
        or not isinstance(issue.get("identifier"), str)
        or not issue["identifier"].strip()
        or not isinstance(issue.get("url"), str)
        or not issue["url"].strip()
    ):
        raise GuardError("Linear issueCreate mutation did not return a confirmed issue (id, identifier, url).")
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
        "check-mcp",
        help="Offline schema preflight for a Linear MCP save_issue payload JSON file.",
    )
    p_mcp.add_argument("payload", help="Path to MCP payload JSON file (or '-' for stdin).")

    p_create = sub.add_parser(
        "create", help="Validate against live Linear catalog and create the issue."
    )
    p_create.add_argument("draft", help="Path to draft JSON file (or '-' for stdin).")
    p_create.add_argument(
        "--team",
        default=None,
        help="Linear team key (required unless $LINEAR_TEAM_KEY is set).",
    )
    p_create.add_argument(
        "--workspace",
        default=None,
        help="Linear organization urlKey or UUID to pin against cross-workspace writes ($LINEAR_WORKSPACE_SLUG). Required unless --team-id is set.",
    )
    p_create.add_argument(
        "--team-id",
        default=None,
        help="Linear team UUID to pin against same-key cross-workspace collisions ($LINEAR_TEAM_ID). Required unless --workspace is set.",
    )
    p_create.add_argument(
        "--initiative",
        default=None,
        help="Optional initiative slugId/id/name that the target project (direct or parent-inherited) must belong to ($LINEAR_INITIATIVE_SLUG).",
    )

    args = parser.parse_args(argv)
    try:
        if args.command == "validate":
            draft = _read_json_file(args.draft)
            clean = validate_draft(draft)
            if args.catalog is not None:
                if not args.catalog.strip():
                    raise GuardError("Empty `--catalog` argument is not allowed.")
                catalog = _read_json_file(args.catalog)
                if not isinstance(catalog, list):
                    raise GuardError("Catalog file must be a JSON array of issue objects.")
                dup = find_duplicate_issue(clean["title"], catalog)
                if dup is not None:
                    raise GuardError(
                        f"Potential duplicate of existing issue {dup.get('identifier')}: {dup.get('title')}"
                    )
            print(json.dumps({"ok": True, "scope": "offline_draft", "draft": clean}, indent=2))
            return 0

        if args.command == "check-mcp":
            payload = _read_json_file(args.payload)
            result = validate_mcp_save_issue_payload(payload)
            print(json.dumps({"ok": True, "payload": result}, indent=2))
            return 0

        if args.command == "create":
            def _opt_pin(cli_val: str | None, env_name: str, flag_name: str) -> str | None:
                if cli_val is not None:
                    if not cli_val.strip():
                        raise GuardError(f"Empty `{flag_name}` argument is not allowed.")
                    return cli_val.strip()
                if env_name in os.environ:
                    env_val = os.environ[env_name]
                    if not env_val.strip():
                        raise GuardError(f"Empty `{env_name}` environment variable is not allowed.")
                    return env_val.strip()
                return None

            team_key = _opt_pin(args.team, "LINEAR_TEAM_KEY", "--team")
            if not team_key:
                raise GuardError("Missing team key: pass --team <KEY> or set $LINEAR_TEAM_KEY.")
            workspace_slug = _opt_pin(args.workspace, "LINEAR_WORKSPACE_SLUG", "--workspace")
            team_id_pin = _opt_pin(args.team_id, "LINEAR_TEAM_ID", "--team-id")
            initiative_slug = _opt_pin(args.initiative, "LINEAR_INITIATIVE_SLUG", "--initiative")

            draft = _read_json_file(args.draft)
            transport = make_http_transport(os.environ.get("LINEAR_API_KEY", ""))
            issue = create_issue(
                draft,
                team_key=team_key,
                transport=transport,
                workspace_slug=workspace_slug,
                team_id_pin=team_id_pin,
                initiative_slug=initiative_slug,
            )
            print(json.dumps({"ok": True, "issue": issue}, indent=2))
            return 0
    except (GuardError, OSError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
