"""Compare two maintainer observations from stdin. Never changes issue state."""
import json
import sys


FIELDS = ("surface", "version", "environment", "reproducer", "cause")


def unique_keys(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("repeated field")
    return result


def observation(value):
    if not isinstance(value, dict) or type(value.get("id")) is not int or value["id"] <= 0:
        raise ValueError("expected a positive issue number")
    if value.keys() - {"id", "verified", *FIELDS}:
        raise ValueError("unknown observation field, put appeal and reopened at the top level")
    fields = []
    for key in FIELDS:
        field = value.get(key, "")
        if not isinstance(field, str):
            raise ValueError(f"expected text for {key}")
        fields.append(field.strip())
    if type(value.get("verified", False)) is not bool:
        raise ValueError("verified must be boolean")
    return tuple(fields) if value.get("verified") and all(fields) else None


def recommend(report, canonical=None, *, appeal=False, reopened=False):
    left = observation(report)
    right = observation(canonical) if canonical is not None else None
    if type(appeal) is not bool or type(reopened) is not bool:
        raise ValueError("appeal and reopened must be boolean")
    result = dict(id=report["id"], duplicate_of=None, appeal=appeal, reopened=reopened)
    if reopened:
        return dict(result, action="keep_open")
    if appeal:
        return dict(result, action="review_for_reopening")
    if not left or not right or report["id"] == canonical["id"]:
        return dict(result, action="request_evidence")
    if left != right:
        return dict(result, action="keep_distinct")
    result["duplicate_of"] = canonical["id"]
    return dict(result, action="suggest_link")


if __name__ == "__main__":
    try:
        print(json.dumps(recommend(**json.load(sys.stdin, object_pairs_hook=unique_keys)), sort_keys=True))
    except (ValueError, TypeError) as exc:
        sys.exit(f"invalid triage record: {exc}")
