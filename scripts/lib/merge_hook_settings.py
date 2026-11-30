"""Merge the shipped hook snippet into project settings, preserving user entries."""
import json
import os
import sys
from pathlib import Path


def basename(command):
    head = (command or "").split(" --", 1)[0].strip()
    return Path(head.removeprefix("bstack hook ")).name


def stale_legacy_path(command, name):
    # Legacy bootstrap wrote bare absolute paths, including spaces. Restrict
    # recovery of unmarked entries to missing targets at the shipped location.
    script = command.removeprefix("python3 -I ").split(" --", 1)[0]
    return (script.startswith("/") and script.endswith("/scripts/" + name)
            and not os.path.exists(script))


def merge(current, template, plugin_hooks):
    events = current.setdefault("hooks", {})
    for event, blocks in list(events.items()):
        for block in blocks:
            block["hooks"] = [h for h in block.get("hooks", [])
                              if basename(h.get("command")) not in plugin_hooks]
        events[event] = [block for block in blocks if block["hooks"]]
        if not events[event]:
            del events[event]

    for event, entries in template["hooks"].items():
        for entry in entries:
            for hook in entry["hooks"]:
                name = basename(hook["command"])
                if name in plugin_hooks:
                    continue
                blocks = events.setdefault(event, [])
                found = False
                managed = False
                for block in blocks:
                    if block.get("matcher") != entry.get("matcher"):
                        continue
                    kept = []
                    for existing in block.get("hooks", []):
                        if basename(existing.get("command")) == name:
                            if (existing.get("_bstack_primitive") == hook["_bstack_primitive"]
                                    or stale_legacy_path(existing["command"], name)):
                                if managed:
                                    continue
                                managed = True
                                existing["command"] = hook["command"]
                                existing["_bstack_primitive"] = hook["_bstack_primitive"]
                            found = True
                        kept.append(existing)
                    block["hooks"] = kept
                blocks[:] = [block for block in blocks if block["hooks"]]
                if not found:
                    blocks.append(dict(entry, hooks=[hook]))


if __name__ == "__main__":
    settings, snippet = map(Path, sys.argv[1:3])
    current = json.loads(settings.read_text()) if settings.exists() else {}
    before = json.dumps(current)
    plugin_hooks = (set(os.environ.get("BSTACK_PLUGIN_HOOK_BASENAMES", "").split())
                    if os.environ.get("PLUGIN_PREFERRED") == "1" else set())
    merge(current, json.loads(snippet.read_text()), plugin_hooks)
    if json.dumps(current) != before:
        if sys.argv[3:] == ["1"]:
            print("  [dry-run] would add or migrate project hooks")
        else:
            settings.parent.mkdir(parents=True, exist_ok=True)
            settings.write_text(json.dumps(current, indent=2) + "\n")
            print("  [wire] updated project hooks")
