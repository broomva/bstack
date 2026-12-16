# Changelog

## 0.60.0 — 2026-12-15

### Bootstrap Node 24 workflows and check feature coverage by default

- Generated projects, reference workflows and bstack CI use Node 24 actions.
  CI checks the action versions in a freshly generated project and the shipped workflows.
- Bootstrap adds a feature map and checks for new production lint suppressions.
  Doctor reports both checks as advisories. The generated workflow enforces them
  on pull requests and default-branch pushes.

### Migration

- Update self-hosted runners to v2.327.1 or later for Node 24.
  Bootstrap preserves existing workflow files. Update existing uses of checkout,
  setup-python and upload-artifact to v7 and github-script to v9.
- Map product files under src, app and lib to features and verification commands
  before changing them. The starter map covers scripts.

## 0.59.1 — 2026-12-15

### Fix the skills installer guidance and select the current CLI

- Explain that current skills releases include files next to a remote
  repository's root `SKILL.md`. Keep recovery instructions for partial
  installs and use bootstrap to configure the workspace.
- Install companion skills through `skills@latest` by default. Existing
  explicit installer overrides remain available.

## 0.59.0 — 2026-12-09

### feat(leverage): the L3 governor measures again — fleet m6, m7 outward floor, unmeasured setpoints, agent wait time

- **`scripts/leverage-fleet-sensor.py` (new).** Reads every Claude Code and Codex
  transcript on the host and writes `.control/leverage-fleet-state.json`. m6 is
  classified by the git repo each edit lands in (`fleet.product_repos` /
  `fleet.meta_repos`), counting tool edits, Codex `apply_patch` and shell writes.
  Read from one checkout's Claude transcripts, m6 saturated at 1.0 by construction:
  in the workspace that motivated this it read 1.00 at checkout scope and 0.17
  (7 days) / 0.44 (30 days) across the host. Edits are windowed by their own
  time, and a Codex edit belongs to the turn that made it, so a resumed or
  subagent file that replays its parent adds nothing. The raw block
  keeps the tool-edits-only value, so the shell heuristic's effect is visible. It
  also measures agent wait time: w1 idle share with waits capped at 30 min, w2
  median reply latency, w3 sessions waiting at once. The sensor runs in the
  background at SessionStart, throttled to every 6 h.
- **m7 `outward_artifact_floor` is measured.** `leverage-ship-sensor.py` counts
  merged PRs by `fleet.author_allowlist` in `fleet.product_repos` over the window,
  plus door receipts. It reports 1.0 when anything shipped, 0.0 when every product
  repo was read and none had a merge, and null when an unreachable repo leaves the
  window unprovable. This uses a merge-count query of its own: the m6s query's
  200-PR cap is below a busy product repo's weekly merges. A 1.0 ages with its
  newest artifact; a 0.0 is acted on only while under 6 h old, and the brief
  prints its age; a 0.0 also needs a scan that read every source
  (`complete_negative_coverage`). The ship sensor refreshes every 5 h (was 24 h).
  `leverage-fleet-state.json` is registered in `references/paths.toml`.
- **A declared setpoint with no reading is reported as `unmeasured`.** Before this,
  `evaluate()` iterated only measured metrics, so m7, declared on 2026-08-16, never
  appeared, and the brief said "All graded setpoints within target". The brief and
  the human view now name every unmeasured graded setpoint and certify nothing
  while one exists.
- **SessionStart regrades against the latest ship and fleet state.** Both sensors
  run in the background and finish after the Stop hook writes its cache. Without
  this, a fresh m7 would wait for the next Stop.
- L3 closure counts a fleet-scope m6 or a measured m7 as positive evidence. The
  fleet sensor is an L3 path in `l3-stability-pretool-hook.sh`.
- Tests: `fleet-sensor`, `outward-floor` and `leverage-l3-wiring`, all
  mutation-checked. `hook-python-isolation` points the fleet sensor at empty roots
  so it never reads the host it runs on.

### Migration

Add a `fleet:` block to `.control/leverage-setpoints.yaml` (see the template).
Until `product_repos`, `meta_repos` and `author_allowlist` are set, m6 stays at
checkout scope and a graded m7 shows as **UNMEASURED** in the SessionStart brief.
That warning is the intended reading; it is not a regression. Workspaces that do
not declare m7 see no change. Add `.control/leverage-fleet-state.json` to
`.gitignore` beside the other sensor state files.

## 0.58.0 — 2026-12-03

### The primer fits every harness: one table row per primitive, and a record of what each harness loads (BRO-4351)

A primer is injected into every session, and Codex and Antigravity cut what does not fit.
`AGENTS.md.template` was 44,166 bytes and 540 lines. Measured with real sessions:
Codex cut the chain of `AGENTS.md` files between 31,000 and 34,500 bytes (its documented
budget is 32,768), so the template's last quarter never reached the model; Antigravity documents a cut at 24,000 bytes per
file; Claude Code's documented target is under 200 lines. The same measurements showed
that Claude Code read only `CLAUDE.md`, whose table summarised each primitive without
its trigger list.

- **`AGENTS.md.template` is the map** (116 lines, 13,614 bytes): the philosophy, one
  table row per primitive (purpose, invariant, trigger), and pointers. The twenty full
  rules moved to `references/primer-rules.md` as they stood (two references to "this
  file" now name the primer), with the composition loop, the plugin-skill detail,
  federation, the self-improvement loop and the note on enforcement strength. The
  one-line Conversation Capture section is gone; the Bridge (P1) row covers it.
- **`bstack primitive <Pn>`** prints one rule (also by number or short name;
  `loop` and `precedence` print those sections). The primer also gives the rules
  file's path and URL, for a session where `bstack` is not on the path.
- **`CLAUDE.md.template` is `@AGENTS.md`** plus the Claude Code hooks table. One text
  serves every harness, so the two files cannot drift.
- **`references/primer-chain.md` and `primer-chain.json`** record which files each
  harness loads and what it keeps, and say for each statement whether a session
  confirmed it or it comes from documentation. `scripts/primer-chain-probe.sh`
  re-measures the probe-confirmed ones with real sessions against the results recorded in the script,
  bracketing Codex's size cut (not part of CI).
- **`scripts/primer_import.py`** prints a primer with its `@path` imports expanded,
  following Claude Code's import rules (not its size limits); doctor uses it to read
  an importing `CLAUDE.md`. bstack ships no
  size check for a workspace's primer: a draft of one was withdrawn in review because
  it could not say truthfully what each harness loads in total. A test holds bstack's
  own template to the recorded limits.
- **`bstack doctor`**: a `CLAUDE.md` that imports `AGENTS.md` is read as Claude Code
  loads it (§2); before, doctor checked the one-line stub and reported every row
  missing. The naming rule and index are then checked once, in `AGENTS.md` (§9).
  Through an import, an `AGENTS.md` in the earlier section form satisfies §2
  as well, so a repaired or half-migrated workspace reports no false gaps. A
  governance file that exists but cannot be read is one gap in §1 that names it, and
  no later section reports its content as missing; an import that cannot be read is
  one gap that names the path. Without `python3`, a `CLAUDE.md` with
  `@AGENTS.md` at the start of a line or after a space is reported as not checked,
  because doctor cannot tell an import from a fenced example of one. A primitives table row counts as the primitive's entry (§3)
  and its Trigger column as the rule (§4).
- **`bstack repair`** still backfills the philosophy section and the retrieval
  paragraph into primers written by earlier versions.
- `tests/primer-chain.test.sh` fails if the shipped template outgrows a limit, and
  covers import expansion, `bstack primitive` and doctor's two new forms. `tests/template_lockstep.test.sh` now checks the single-source shape.

### Migration

Existing primers are not rewritten: bootstrap never overwrites `AGENTS.md` or
`CLAUDE.md`, and doctor accepts the earlier `### Pn` section form as before. A primer
written by an earlier bootstrap is about 44 KB: compare `wc -c AGENTS.md` with the
limits in `references/primer-chain.md`. To adopt the new shape, replace the `### Pn`
sections with the template's table and make `CLAUDE.md` an import of `AGENTS.md`.

## 0.57.2 — 2026-12-03

### session-loops hook: the review's last minors (BRO-4321)

- A `#` glued to a closing quote (`workspace: "/ws"#x`) is malformed YAML and fails
  closed; a comment needs whitespace before it.
- Tests now prove a quoted workspace's roots apply (double quotes with a trailing
  comment, and single quotes), not merely that the line is not misread as a path,
  and that a valid symlinked `config.yaml` (a dotfiles manager) is read like the file
  it points to. 0.57.1's entry said every fail-closed case had a public companion;
  that was not yet true, and is reworded there.
- `tests/session-loops-hook.test.sh`: 128 checks.

## 0.57.1 — 2026-12-03

### session-loops hook: config and roots-file edges fail closed (BRO-4321)

Findings from the 0.57.0 review (P20 round 4) and the first review of this change,
each with a test that fails when the fix is reverted:

- `workspace:` in `~/.bstack/config.yaml` is read as YAML reads it: surrounding quotes
  are dropped, a `#` after whitespace starts a comment, and spaces inside the path
  are kept (`bstack-config set` writes the value verbatim). An empty or comment-only
  value is unset. An unterminated quote, or text after the closing quote that is not
  a comment, fails closed.
- A configured workspace (env var or `config.yaml`) that does not exist fails closed.
  It is a misconfiguration, and its roots may apply. Only the unconfigured default,
  `~/broomva`, may be absent and mean "no workspace".
- In `private-scope-roots.txt` a whole-line `#` is a comment. A line containing
  whitespace followed by `#` fails closed, uncached: it could be a comment after a
  root or a path containing ` #`, and either guess can make a private checkout
  public.
- A root that is the home directory fails closed, uncached.
- A `config.yaml` that is a dangling symlink (its target unmounted or moved) fails
  closed instead of reading as absent.
- New tests also cover two `workspace:` lines (the last wins), single quotes, a
  comment after a closing quote, a tab before `#`, a symlinked roots file (refused by
  the path reader: fail closed) and a cached `"private": 0`. Most fail-closed cases
  have a companion whose correct answer is public; 0.57.2 adds the ones this entry
  claimed and lacked.
- `config.yaml` forms that `bstack-config` never writes (a value on the next line,
  quoted keys, flow mappings, YAML escapes inside quotes) are not parsed; they are
  tracked separately.
- `tests/no-private-names.test.sh` reads files with `errors="replace"`, so a file that
  is not valid UTF-8 is still scanned. Its self-test plants one.
- `tests/session-loops-hook.test.sh`: 123 checks.

## 0.57.0 — 2026-12-02

### The plugin writes nothing on a machine outside the Broomva workspace (BRO-4316)

`hooks/session-loops-hook.py` runs on every Stop, prompt, SessionEnd and Cron tool call.
It used to create `~/.broomva` on any machine where a session scheduled a cron. It also
named private client checkouts in its source. bstack is being listed on aitmpl.com, so
people outside the workspace will install the plugin.

- The hook writes only into a `BROOMVA_HOME` (default `~/.broomva`) that already exists.
  It never creates it. A plain plugin install gets no files from this hook.
- The private-scope roots (checkouts whose cron prompts are recorded as `scope: sri`
  with no prompt text) are no longer in the hook. The hook reads them from the
  workspace's `private_scope_roots` file (`private-scope-roots.txt`, registered in
  `references/paths.toml` and resolved by `scripts/broomva_paths.py`, so the current
  and legacy repo layouts both work). One root per line: `~` or `~/...` is the home
  directory, any other relative path is relative to the workspace.
- The workspace is found from `BROOMVA_WORKSPACE`, `MAESTRO_WORKSPACE` or
  `BSTACK_WORKSPACE`, else the `workspace:` key of `~/.bstack/config.yaml` (`~`
  expanded, an inline comment dropped, a home directory refused), else `~/broomva`.
  `~` in a root is the account's home through the same reader, so an empty `HOME`
  never turns `~/x` into `/x`.
- Every scope input (the roots file, config.yaml) is read by one function that
  answers absent, unknown or its lines, and every configured path is expanded by one
  function through the path reader.
- Fails closed: a roots file or config.yaml that exists but cannot be read or holds a
  NUL byte, a
  workspace that is set but cannot be resolved, a `~user` root, or a git error other
  than "not a git repository" (git runs with `LC_ALL=C`, so any locale) marks
  the checkout private for that call, uncached. A cached answer is kept only with
  the roots file's fingerprint (path, mtime, size), so adding a root takes effect in
  running sessions.
- A relative `HOME` is refused as well as a relative `BROOMVA_HOME`.
- Client names and ticket keys are gone from shipped code, tests and fixtures. The
  new `tests/no-private-names.test.sh` holds the names and the client tracker's
  ticket prefix only as SHA-256 hashes. It hashes every window of each line's letters
  and digits (so a name inside a longer identifier is found) and every ticket-key
  prefix, in file contents and paths; its self-test plants synthetic tokens.
  `CHANGELOG.md` and `specs/` are history and not scanned.
- Tests: `tests/session-loops-hook.test.sh` (96 checks) covers each rule above.

### Migration

A workspace that relied on the old built-in roots must add
`.control/private-scope-roots.txt` before upgrading (broomva/workspace does this in the
same change). Otherwise cron prompts from those checkouts keep their 120-character
prompt head on the local loop stream.

## 0.56.1 — 2026-12-01

Doctor checks whether Git actually runs the installed pre-commit hook. Bootstrap preserves existing executable Git hooks and inherited hook configuration.

## 0.56.0 — 2026-11-30

### Generated project template and portable project checks

Bootstrap installs CI for registry replay and doctor. The public project template also compares its tracked files and executable modes with a fresh bootstrap.

## 0.55.0 — 2026-11-29

### feat(bootstrap): bootstrap ends with a rule registry that replays the control gate it wired (BRO-4147)

bstack's own tests check the control gate inside the bstack repository
(`tests/hook-python-isolation.test.sh`). Nothing checked it in the workspace it is installed
into. The `correct` skill (broomva/skills) does that. It keeps a rule registry in the
workspace's governance folder and replays each rule's proofs and controls through the hook
entry the harness would run. Bootstrap now calls it and ships the rows for bstack's own
hooks.

- **`references/rules-pack.yaml`** — five rows that replay `scripts/control-gate-hook.sh`,
  entries for the five hooks bootstrap wires that enforce nothing, and two `gap` rows for
  hooks that enforce something and are not replayed (the git pre-commit rate gate, and the
  Stop hook that continues a stalled arc; BRO-4159). The gate matches regular expressions,
  so each rule says what it is for and then quotes the pattern that is all the gate enforces
  of it. Ways found so far to do what a rule forbids without matching its pattern are known
  misses in the rows, each with its ticket (BRO-4169; BRO-4159 for the shell redirect into a
  secrets file);
  they are examples, not a complete list, and the replay counts them in its output. No row is certified by a real harness session.
- **Bootstrap phase 3.7** runs `scripts/rules-registry.sh`, which finds the skill and runs
  its `correct.py init --pack references/rules-pack.yaml`, and reports the skill's exit
  status. A workspace with no registry gets one (the skill's starter rule plus the pack)
  and it is replayed. In a workspace that has one, phase 3.7 writes no
  registry, policy or hook file; the workspace is replayed and told which rows of the pack it lacks or holds differently.
  Bootstrap's earlier phases work there as before (they scaffold a policy file, settings and
  hook scripts that are missing): a custom `.githooks/pre-commit` is moved
  to `.pre-commit.local`, and the settings file gains the gate's `MultiEdit` entry. A
  replay runs the workspace's own hooks and the registry's own commands (`proof_test`,
  `applies`), with the caller's environment; they are the workspace's code and write what
  they write (the starter hook leaves `scripts/__pycache__`). Replaying a registry trusts it.
  A failure in the phase never aborts bootstrap. Bootstrap needs `python3` before it reaches
  the phase, as it did before this version. The phase's output goes to the terminal as it happens. It waits for the
  skill as bootstrap waits for every tool it calls; there is no time limit, and Ctrl-C
  stops both. Without a copy of the skill that has `init --pack` it prints the install
  command and writes no registry. `BSTACK_SKIP_RULES=1` skips the phase.
- **`bstack rules`** runs the skill's `status` by default and reports which parts of bstack's
  pack are missing or differ. `bstack rules check` replays the existing registry. The registry
  is written by bootstrap; `bstack rules init` is refused and points there. The CLI passes through the skill's
  exit status.
- **`bstack doctor`** says, as an advisory line, what is at the rule registry's name in the
  workspace it audited: present, something that is not a file, none, or unknown (the name
  could not be checked: a folder that cannot be looked into, or a symlink loop). It reads
  the name as the correct skill does, through one probe (`scripts/lib/registry_state.py`,
  the skill's own stat rule), which `bstack rules` uses too. It prints no path or command, starts no skill and no hook, is hidden by `--quiet`, and
  changes neither the totals nor the exit status.
- **A new restriction.** The skill's starter rule comes with a hook that refuses edits on
  `main` and `master`. A workspace that gets its registry from this phase has that hook
  from then on. The skill says so when the hook is written, before the replay, and
  bootstrap shows it at once.
- **Upgrading a workspace bootstrapped before 0.55.0.** The rule runner reads the policy
  file's hard gates from a `gates.hard` list, and a policy file scaffolded before 0.55.0 has
  none unless its owner has added one. bstack does not edit the policy file, and this note prescribes no edit: what belongs
  in the list is the policy's own gates that carry a `pattern:`, and only its owner knows
  them. Until the policy file declares the list, the replay says it cannot read the hard
  gates and exits 1, and bootstrap points here. A policy whose owner has already declared a
  valid `gates.hard` list replays without this step.
- **`correct` joins the required roster** (`references/companion-skills.yaml`), both plugin
  marketplaces (`./governance/correct`), and the install check in `SKILL.md`.
- **fix: the control gate is registered for `MultiEdit`.** The hook has handled the
  tool, and the settings snippet registered it for `Bash`, `Write` and `Edit` only, so a
  MultiEdit on a secrets file was never sent to it. Found by the replay. A MultiEdit whose
  path matches one of the gate's path patterns is refused from this version on, including
  harmless ones such as a file named `credentials-guide.md`.
- **Bootstrap says when a hook script it keeps differs** from this version's copy. It kept such a
  script without a word.
- **`gates.hard: []` in the policy template.**
- **Limits.**
  - `scripts/control-gate-hook.sh` is not changed by this version. It reads
    `.control/policy.yaml`. The skill's registry reads `.broomva/policy.yaml` when one is
    there, else `.control/policy.yaml`. In a workspace with a policy file in each folder
    the gate enforces the `pattern:` lines of one and the registry's completeness check
    accounts for the gates of the other: completeness asks for no row for a pattern that is
    only in `.control/policy.yaml`, and the gate does not enforce a pattern that is only
    in `.broomva/policy.yaml`. Removing `.control/policy.yaml` leaves the gate with no policy
    patterns. Bootstrap prints nothing about any of this; its doctor phase reports a name
    that is under both folders. Bootstrap also still scaffolds `.control/policy.yaml` in a
    workspace whose policy is in `.broomva/`, which makes it such a workspace (BRO-4200;
    the scaffold and the readers predate this version).
  - With the bstack plugin enabled, six of the hooks bootstrap would wire come from the
    plugin's `hooks.json` (which carries other hooks of the plugin's own as well), and the
    runner does not read that file (BRO-3811). The replay then covers the hooks in the settings
    files only, and bootstrap says so after the phase.
  - A registry that exists is never edited. Rows the pack gains in a later release are
    listed by bootstrap (the skill exits 3 when the replay passed) and are copied by hand.
  - bstack sets no time limit on the replay. The skill's runner limits each case it
    replays, so a registry with many rows can still take minutes, and a copy of the skill
    that hangs holds bootstrap until it is stopped by hand.
  - Besides its own patterns the gate enforces every line of the policy file of the form
    `pattern: <regex>`, under any key, and does not read a line that begins `- pattern:`.
    It takes the rest of the line as the pattern, a trailing `# comment` included.
    The registry accounts only for patterns under `gates.hard` (BRO-4169).
  - A workspace whose name ends in a space gets no registry: the skill drops trailing
    whitespace from git's top level and refuses it (BRO-4268); bootstrap says so and goes on.
  - A workspace whose path has a space or a `'` in it gets hook commands that cannot run; the first replay fails the gate's rows.
    A `"` in the path stops bootstrap's hook setup with exit 1 before phase 3.7, as before this version
    (BRO-4184; it predates this version, and nothing reported it before).
  - A replay runs the workspace's hooks, and the skill's starter hook leaves
    `scripts/__pycache__` in the workspace (BRO-4185).
  - `bin/bstack` and `scripts/rules-registry.sh` are safe under a caller's `CDPATH`. `scripts/bootstrap.sh` and
    other bstack scripts, called by a relative path with `CDPATH` set, are not (BRO-4204; it
    predates this version).
  - The skill is looked for in `~/.claude/skills/correct` and `~/.agents/skills/correct`. A
    copy installed another way (a plugin marketplace cache) is named with `BSTACK_CORRECT`.
  - `tests/rules-pack.test.sh` runs against one pinned commit of the skill
    (`.github/workflows/ci.yml`), not against whatever copy a user has installed.
- **What an earlier draft of this change had and this one does not.** A `verify` command,
  a doctor section that replayed the registry, a script that added `gates.hard` to an
  older policy file, and a time limit on the replay. Review rounds found defects in each,
  mostly where they re-derived something the skill already decides, and they were cut.
  `bstack rules [status|check]` came back in this version as a thin caller of the skill's
  own commands, and doctor's §34 as a check that a registry file is there (BRO-4192).
- **`bstack rules` and doctor §34.** `bstack rules` runs the skill's `status` (the default)
  or `check` on one workspace, chosen in one place (`select_workspace` in
  `scripts/rules-registry.sh`): `$BROOMVA_WORKSPACE` as given, else the current directory.
  The configured default workspace is not read: its reader keeps the first word of the
  config line and the resolver falls back to the current directory, so it cannot say for
  certain which directory was meant (BRO-4267). The skill gets the physical path of the
  directory meant; a name holding a newline or beginning with `~` is refused before the
  skill runs. Doctor's §34 only says whether a registry is there (in the workspace doctor
  audits, which can be the configured one). Of the `bstack`
  commands only bootstrap writes a registry; its script, `scripts/rules-registry.sh init`,
  writes only into the workspace `BROOMVA_WORKSPACE` names and refuses without one. A
  `BSTACK_CORRECT` holding a newline is refused; the caller's `GIT_DIR`/`GIT_WORK_TREE`
  are cleared for the script and the skill. Doctor's own workspace discovery is unchanged.
  Any skill exit status other than 0 and 3 is named
  on stderr, and an exit 2 with nothing at the registry's name points at `bstack bootstrap`. The copy of the skill it finds runs as the user's own code, with the
  user's environment; the text check that picks it tells an old copy from a new one and is
  not a trust check. From a subdirectory, `bstack rules` reads that subdirectory, while
  doctor audits the workspace its resolver finds; discovery from subdirectories, linked
  worktrees and `.broomva/`-only workspaces is BRO-4267.
- **Test:** `tests/rules-pack.test.sh` bootstraps scratch repositories under scratch home
  directories, with git reading no outside configuration and every `BSTACK_*` variable of
  the caller dropped, on both wiring paths (every hook by hand, and plugin preferred). The
  rules must quote the gate's nine patterns character for character. A fresh bootstrap
  replays with exit 0; a second one writes no registry file and leaves the registry as it
  was (its replay can recreate the starter hook's `scripts/__pycache__`). Removing any one of the nine patterns makes exactly
  one row of the registry fail, the one that replays it, and each rule must quote exactly
  the patterns its row replays. An allow-all gate fails all five
  of the pack's hook rows. Also covered: a policy file from before 0.55.0, before and after
  it declares its hard gates; a policy in each governance folder; a registry that differs
  from the pack; a skill that is missing, too old, crashes, or is still running when its
  first line must already be on the terminal, or ends with 127 itself; a skill path that
  begins with a dash; `bstack rules` and doctor from another checkout with a configured
  workspace; `bstack rules init` refused, and the wrapper's `init` refusing without a
  named workspace and writing where `BROOMVA_WORKSPACE` names; a named workspace or
  skill path holding a newline or beginning with `~`; a stray `GIT_DIR`; an ignored file
  whose name holds a newline; no `python3`; no `HOME`; `CDPATH` set. The number of assertions is asserted.
  `tests/plugin-preference.test.sh` now expects the gate under four matchers.

## 0.54.0 — 2026-11-29

### feat(paths): register legacy machine writer folders (BRO-4251)

- Add registry names for remote heavy-run coordination, the local CI runner,
  worktree reaper state, the ask decision log, and three installed hook bundles.
  Destinations follow `move-tool` by legacy root. The reaper goes to
  `config/worktree-reaper`, and the hook bundles go to `data/ask-decisions`,
  `data/ask-preflight`, and `data/workspace-hooks`.
  The generated Python, shell, and Rust readers use the legacy path until the
  registered destination exists.
- Doctor §31 identifies baselined folders with a registered destination as
  "registered, move pending."

Writer adoption and folder moves follow in later steps.

## 0.53.0 — 2026-11-29

### fix(paths): exclude home directories from workspace discovery (BRO-4253)

- The path registry resolves the workspace for the leverage sensors, the plugin
  hook guard, the SessionStart wakeup and the L3 audit hook. It refuses the
  environment and account homes by filesystem identity, including symlinks,
  case aliases and dotfiles repositories.
- Governed directories outside git still work. A session elsewhere skips the
  workspace hooks. The sensors report refused workspaces in JSON, and the ship
  sensor can still run fixtures and read-only measurements without a workspace.
- Route the bridge, promotion audit, budget trend, and other workspace writers
  through the registry. Reject symlinked control directories, check both homes in
  every root resolver, and align governed discovery across Python, Bash, and Rust.

## 0.52.5 — 2026-11-29

### fix(doctor) validate primitive names and IDs in the Short-name index (BRO-4254)

- Doctor §9 checks that each of P1–P20 appears once in the Short-name index and
  uses the canonical short name from `references/primitives.yaml`. Gap messages
  identify the entry to add, remove, or rename.

## 0.52.4 — 2026-11-28

### fix(doctor): the wave check looks in the install; skipped schema sections name their python3 (BRO-4249)

- **Wave check (doctor P19 row).** It looked for `bin/bstack-wave` and `scripts/wave.py`
  in the workspace. They ship in the bstack install, and `bstack wave` runs them from
  there, so a workspace without its own copies got a gap. It now looks in the install.
- **Skipped schema sections.** The §10 and §11 skip lines name the `python3` they
  checked, so a skip caused by a different interpreter first on `PATH` is visible.
- **Tests.** `tests/doctor-false-gaps.test.sh`: six cases, including each half of the wave check (no `scripts/wave.py`, no `bin/bstack-wave`, a non-executable one). Each runs under a temp
  `HOME` with every fixture setup asserted. Reverting either change fails its case.
- **Not changed.** Doctor §9 keeps its wording contract: a primer passes with the
  templates' rule sentence and Short-name index line. The leverage sensors' fallback
  to the current directory, which let a session started in `$HOME` write a state
  folder there, is tracked in BRO-4253.

## 0.52.3 — 2026-11-27

### docs(primitives): the P20 round budget points to the cross-review skill (BRO-4180)

- **What was wrong.** `references/primitives.md`, `assets/templates/AGENTS.md.template`
  and `assets/templates/CLAUDE.md.template` restated the review round budget in five
  places ("3 free rounds, 4–7 earned, ≥8 human, stops absorbing"). The cross-review
  skill changed on 2026-11-19 and no longer escalates to a person by round count, so
  a newly scaffolded primer disagreed with the skill it names as the implementation.
- **What changed.** The five places now point to the skill: `cross-review round budget`
  decides whether another round may run, and the agent follows the status it returns.
  The stratum A row in the two long-form files no longer pins `-m gpt-5.4`; it names
  the read-only sandbox flag and points to the skill's strata table.
- **Not changed.** `scripts/cross-review.py` (`bstack cross-review`) still
  defaults to `gpt-5.4` and carries its own scoring prompt. `scripts/bootstrap.sh`
  keeps an existing `AGENTS.md` and `CLAUDE.md`, so a workspace rendered from an
  older template keeps the old sentences until someone edits them.

## 0.52.2 — 2026-11-23

### feat(doctor): ratchet scheduled jobs and hooks: a new or changed entry must be acknowledged (BRO-4084)

- **Working-tree entry ratchet (doctor §33).** `scripts/doctor-worktree-entries.py`
  ratchets the identity of each whole scheduled job and hook, and counts them.
  An identity is the SHA-256 of an injective encoding of exactly what the file
  says: every value is a type tag plus an explicit length or count (`s<len>:`,
  `i<text>;`, `f<literal>;`, `t`, `b`, `n`, `l<count>:`, `d<count>:` with keys in
  byte order, `D<len>:` for a plist date, `B<len>:` for data, `U<n>;` for a UID),
  so nothing is joined by a delimiter. A LaunchAgent is encoded as
  `[file name, raw bytes of the plist]`: re-saving a plist in another format or
  with other whitespace changes its identity and must be acknowledged. A hook is
  `[source file, event, matcher ([] when absent, [value] when present), whole hook
  object]`. Hooks files are read without loss: numbers stay their literal text,
  `NaN`/`Infinity` are refused, and a repeated key fails naming the JSON path.
  Reordering keys in a hook object, or entries in a list, changes nothing. The
  baseline is a multiset (schema 4): doctor fails when an identity occurs more
  often than recorded (new, changed, or one more copy), whatever the classifier
  says; fewer is a removal, which passes and is reported. Acknowledging is
  `bstack doctor --baseline-entries --force`, which prints (and with `--json`
  returns) everything it acknowledges; it refuses to overwrite without `--force`.
- **Sources:** `com.broomva.*` LaunchAgents, and every hook object of any type in
  `~/.claude/settings.json` and `~/.codex/hooks.json`. Not read: other labels,
  LaunchDaemons, project-level or managed settings files, other keys of the
  settings file, cron. A hooks file is walked strictly (object; `hooks` object;
  each event a list of objects with a `hooks` list, an optional `matcher` and no
  other key; each hook an object); any other shape fails and names the file and
  the JSON path. A plist must be a dictionary. An unreadable source fails too.
- **An absent source** (no LaunchAgents folder, settings file or Codex file)
  holds no entries and passes, but every run names it (`[info] source not
  present: <path>`; `"sources": [{"source", "present"}]` in `--json`). If it held
  entries at the baseline, each is reported as removed.
- **The annotation is best effort and never decides.** Each entry is annotated
  `flagged` (a tracked file it names, with its repository), `unresolved` (why
  its text could not be read), or `no working-tree file found`. The annotation
  reads only plain text (ASCII letters and digits, `_ - . / : = , + @ %`, space,
  tab, quotes, `& | ; < >`, a leading `~`, exactly `$HOME` and `${HOME}`); in
  plain text a reading may only add candidates, and absolute paths are found by
  asking the file system at every start and end; files are compared by
  (device, inode). It can miss a file reached through a symlinked directory and
  `..`, an unlistable directory, a file system mounted twice, or content
  fetched at run time.
- `--report` lists every entry with its annotation and reads and writes no
  baseline. `--json` prints one object in every mode, errors included (schema 2).
- **Why (review rounds 1–5 of #155):** each round found a text that runs a tracked
  file but was classed clean: a line continuation, a substitution, `=` in a file
  name, letter case, then a symlinked directory with `..`, an unlistable
  directory and a twice-mounted file system. A classifier of shell text over a
  real file system always has another such case, so the ratchet no longer
  depends on it.
- **Tests:** injectivity is a property: a decoder written in the test reads every
  encoding back, and 3200 generated structures (nested lists and dictionaries,
  strings full of tag characters, colons, quotes and non-ASCII, integers of any
  size, real literals, dates, data, UIDs) all decode to themselves; 19 named
  collision cases from the review stay apart or are refused. The generated
  mutation test makes 216 changes (one-character edits of each entry text, one
  more copy of each entry, each non-command hook field, plist keys, a plist
  re-saved with other key order, one byte of whitespace or in binary, additions):
  all fail and name the entry, and 4 reorderings pass. Replacing the encoder with
  `json.dumps(sort_keys=True)`, comparing identities as a set, hashing only the
  command, or passing entries annotated `no working-tree file found` each fails
  the tests.

### fix(ci): a `.control` mention followed by `:` counts (BRO-4083 follow-up)

- `scripts/check_control_readers.py` now counts `.control` followed by a `:`, as
  in `PATH="$HOME/.control:$PATH"`; the mention pattern's right-hand contexts are
  `/`, a quote, a backtick, `:` or the end of a line. The generated left x right
  test grows to 204 combinations, and the PATH string is a named case. On this
  tree no file enters the baseline (81 before and after); the reader test now
  assembles the checker's output line from pieces so it stays off the list.

### Migration

Opt-in, like the machine folder ratchet: a machine without a baseline gets one
`[info]` line and no gap, so its totals and `--strict` result do not change. Run
`python3 -I scripts/doctor-worktree-entries.py --report` to see every entry and
its annotation before running `bstack doctor --baseline-entries`.

## 0.52.1 — 2026-11-21

### feat(doctor): ratchets that report without a person running doctor (BRO-4083)

- **Reader ratchet in CI.** The contract: the ratchet lists every code file that
  mentions the legacy folder name `.control` at all; a pull request may not add a
  file to that list. `scripts/check_control_readers.py` implements it, and
  `ci.yml` runs it as the `control reader ratchet` job. New code spells neither
  folder name and resolves paths through the generated path reader
  (`scripts/broomva_paths.py`, `scripts/lib/broomva-paths.sh`,
  `scripts/lib/broomva_paths.rs`). Existing mentions are grandfathered in
  `scripts/control_readers_baseline.json` (81 files), and the list only shrinks. A
  mention is one pattern: `.control` not preceded by a letter, digit, `_`, `)` or
  `]`, and followed by `/`, a quote, a backtick or the end of a line. Files under a
  directory named exactly `docs`, `research`, `archive`, `.control`, `.broomva` or
  `node_modules` are skipped, matched as whole path components. On a pull request it
  passes `--base-ref <base sha>`, and the PR's baseline may not contain a path the
  base's baseline lacks, except as the `git diff -M` rename of an entry the same
  change drops; the comparison is skipped, with a note, when the base has no
  baseline yet. Limits: a mention assembled from pieces is not found, and a comment
  counts. This count of mentioning files is not the "unpaired readers" count of
  the sensor in `broomva/workspace`. An earlier draft of this PR paired each
  `.control/<area>` with a `.broomva/<area>`; review rounds kept finding new holes
  in that pairing, here and in `broomva/maestro`, so it was removed rather than
  hardened.
- **`--json` on the machine folder check.** `python3 -I scripts/doctor-machine-folders.py
  --json` prints one object, `{"schema": 1, "baseline_recorded_at", "unregistered":
  [{"path", "suggested"}], "grandfathered", "error"}`, with the exit code of the plain
  run (0, 1, or 42 without a baseline). A missing or invalid baseline sets `error` and
  leaves `unregistered` and `grandfathered` null, never an empty list. The plain
  output and exit codes are unchanged.

### Migration

None: the `--json` option is new and the plain output of the folder check is
unchanged. To tighten the reader baseline after removing a reader, replace the
committed file with the output of
`python3 scripts/check_control_readers.py --print-baseline`.

## 0.52.0 — 2026-11-18

### feat(verification): checked review results and versioned evidence contracts

- `bstack cross-review` validates model output before writing a passing receipt.
  Score must equal five 0–2 axes, a pass needs ≥7 and no zero axis, and every
  finding needs evidence plus a falsifiable `settling_observation`. Invalid JSON,
  duplicate keys, missing fields and contradictory passes exit 30 as skipped.
- `bstack verify <review-result|claim-review|measurement|capability-plan> <file|->`
  checks a versioned record. Measurement records distinguish controlled refutation
  from not-detected and inconclusive results. Capability plans retain executable,
  prerequisite-dependent and external proposals; only catalog IDs are returned
  as executable. Structure does not establish truth, isolation or authority.
- Bootstrap installs four canonical `schemas/*.v1.json` contracts, preserving
  existing workspace files. Doctor reports contract drift, companion-checker
  presence and validator fixture results as advisory; gap counts and strict
  status are unchanged. Its validator probe needs both a valid positive control
  and a rejected invalid record.

### Migration

Old model responses without axes or settling observations are no longer accepted
as completed reviews; rerun with the updated prompt. Existing pass/concerns/fail
exit codes remain 0/10/20; invalid responses use the existing skipped code 30.
Review validation uses only Python's standard library. Other `bstack verify`
contracts require optional `jsonschema`; absence exits 2 as inconclusive rather
than claiming validation. Bootstrap does not install dependencies or overwrite
existing versioned contracts. See `references/verification-contracts.md`.

## 0.51.5 — 2026-11-15

### fix(doctor): a passing machine folder ratchet is silent under `--quiet` (BRO-3769)

With a baseline recorded, `doctor --quiet` printed one `[info] grandfathered folder`
line per baselined folder on every run. Those lines now appear only without `--quiet`.
A new folder or a broken baseline still prints its failure and fails doctor in both modes.

## 0.51.4 — 2026-11-15

### feat(doctor): ratchet machine folders into the unified home (BRO-3769)

The machine folder ratchet is opt-in: after a baseline is created, doctor fails when a
new folder appears under the legacy machine roots. The machine-local
baseline is stored under the registry's `machine.state` path; registry legacy entries
are also recognized. No machine inventory is shipped with bstack.

### Migration

To enable it, run `bstack doctor --baseline-roots` on the machine to record its existing
folders. Doctor never changes this baseline. The command refuses to overwrite it;
`--force` explicitly replaces it after review. A machine without a baseline gets one
`[info]` line and no gap, so its totals and `--strict` result do not change; once a
baseline exists, a new folder or a broken baseline fails doctor even without
`--strict`. Other gaps retain their existing exit behavior.
Set `BSTACK_DOCTOR_HOME` to use an isolated home for this scan and baseline.

## 0.51.3 — 2026-11-07

### feat(marketplace): `bstack-skills` plugin — the required companion skills as one install (BRO-3627)

- `.claude-plugin/marketplace.json` gains a second plugin, `bstack-skills`. It installs the bstack primer plus every `required: true` entry in `references/companion-skills.yaml` (14 skills) straight from the broomva/skills monorepo (`source: git-subdir` on broomva/skills' `skills/` folder, `strict: false`, explicit skill paths). It points at `skills/`, not the repo root, because broomva/skills ships its own root `plugin.json` (broomva/skills#308), and a `strict: false` entry over a root that has one fails with "conflicting manifests". It has no `version`, so it follows broomva/skills `main`.
- Install: `/plugin marketplace add broomva/bstack`, then `/plugin install bstack-skills@bstack`.
- Codex: `.agents/plugins/marketplace.json` offers the same `bstack-skills` plugin (same `git-subdir` source and 14 paths): `codex plugin marketplace add broomva/bstack`, then `codex plugin add bstack-skills@bstack`. The `bstack` hooks plugin stays Claude Code only. For every other skill, broomva/skills is now its own marketplace (`/plugin marketplace add broomva/skills`, broomva/skills#308).
- `tests/plugin-marketplace.test.sh` keeps the plugin equal to primer ∪ required roster, keeps the Codex entry's paths equal to the Claude entry's, keeps the `bstack` entry the first versioned plugin at `VERSION` (the one `bstack release tag` reads), proves its own red path, and, when `gh` is authed, resolves every path on broomva/skills `main`.

## 0.51.2 — 2026-11-07

### Fix: test-lock `verify` fails closed on a broken ref-write config under git ≥ 2.56 (BRO-3629)

- git 2.56 moved `core.logAllRefUpdates` and `core.preferSymlinkRefs` out of the core config that every command parses. The files and reftable ref backends now read them only when a ref store opens for writing. A bogus value no longer breaks `rev-parse`, `rev-list`, `cat-file` or `diff-tree`, so `verify` and `list` reported `clean` on a repository whose next ref write would fail. That made `ConfigBlindingTests.test_a_broken_config_fails_verify_closed`, and the required `tests/*.test.sh` check, fail on every PR once GitHub's runner image moved to git 2.56.0.
- `scan()` now type-checks these keys, plus `core.bigFileThreshold` (which `repo-settings.c` now reads lazily), before walking history (`_check_lazy_core_config`). It raises `GitError` (exit 2) on a value git would reject.
- The check covers every occurrence in every config file, not just the winning one, because git's ref backend parses each value in turn. `always` (any case) stays valid for `logAllRefUpdates`. A user with `logAllRefUpdates = always` in `~/.gitconfig` and the `true` that `git init` writes into each repo still verifies clean, and the PreToolUse hook still blocks edits to locked tests. A bogus earlier value with a later `always` fails closed.
- New tests: each key fails `verify` and `list` closed; valid values (`always`, `ALWAYS`, `false`, `true`, `512m`) and multi-occurrence sequences still verify clean; and a bad occurrence fails even when a valid one wins. Verified on git 2.43.0 and a source-built git 2.56.0. Mutants are killed: dropping the call fails 5 cases, and dropping the `always` exception fails 4.

## 0.51.1 — 2026-10-24

### Fix: resync the vendored ask_ledger.py to broomva/workspace@3e1e37575 (BRO-3421)

- The live stamp hook's copy gains the workspace hardening from https://github.com/broomva/workspace/pull/1132: writers open with `O_NOFOLLOW` and refuse symlinks, hard links and non-regular files; the §5.5 lock and write key on the open fd's stored path (matching the Maestro plugin's realpath key); the legacy flock is taken within a finite `--wait`; a ledger replaced during the flock wait exits 75; `load()` is the one read boundary (a FIFO, folder, socket, mode-000 or non-UTF-8 ledger exits 2, never a traceback); a non-text `ask` is a validate error.
- Local BSTACK-ONLY blocks are unchanged. `tests/test_ask_ledger.py` pins the new upstream sha and sha256.

## 0.51.0 — 2026-10-23

### fix(ask_ledger): sync the vendored `scripts/ask_ledger.py` to broomva/workspace@1e4de23a6 (BRO-3410)

The PostToolUse hook `ask-origin-stamp-hook.sh` runs this copy, which predated workspace#1114
(BRO-3406). Its `stamp` took only the flock, so it could race an owner's answer (the Paseo plugin and
Maestro take the control-interface spec's §5.5 mkdir lock). It also overwrote an unverified Maestro
origin (`{via: maestro, session, verified: false}`), routing the owner's answer to whichever session
ran the hook.

The file is now the workspace's, byte for byte, plus marked `BSTACK-ONLY` blocks and lines:

- the `python3 -I` import shim;
- the directory sweep (`validate --all`, `open --all`);
- `archive` refused (exit 2);
- a ledger under `.broomva/asks` resolving its repo (upstream: BRO-3413).

So bstack also gains the workspace's `file` verb, the decision-layer, rich-ask and ideas validation, and
exit code 75 for a busy lock. `bstack asks` still exposes validate, lanes, open and decisions only.

- `tests/test_ask_ledger.py`:
  - Every test takes the §5.5 lock under a scratch `MAESTRO_PASEO_ASK_LOCKS` (an autouse fixture), never
    the live lock root.
  - The old pin hashed one vendored block. The new one strips the `BSTACK-ONLY` text and requires the
    workspace file's sha256, so an unmarked edit, or a resync that forgets the pin, goes red offline (with
    a positive control).
  - Hook-path tests run the script as the hook does (`python3 -I … stamp`). A stamp, with or without
    `--force` or `--ask`, leaves a Maestro origin alone; only `--ask A --force` replaces it. A stamp under
    a held §5.5 lock exits 75 and writes nothing. `archive` is refused and writes nothing. Both asks homes
    resolve their repo.
- Checked once by hand, not in CI: the workspace's own suite (`scripts/test_ask_ledger.py` at 1e4de23a6)
  passes against this file, except its tests that read the workspace's shipped
  `.control/` ledgers and `test_stamp_and_archive_exit_75_on_a_busy_lock`, whose `archive` half bstack
  now refuses.
- `.broomva/asks` support is the ledger's own repo resolution only: the stamp hook's filter and the
  `--preauth` default still name `.control/` (the migration, BRO-3216/BRO-3413).

### Migration

- `validate` is stricter, hence a minor version. An open ask raised on or after 2026-09-21 must carry the
  decision layer (headline, stakes, why_you, options), as the workspace already required. A ledger that
  passed 0.50.0 can fail now; `validate` names each ask and the missing field.
- `archive` exits 2 in bstack. The workspace's copy reads a bare `#N` as broomva/workspace#N, so in any
  other repo a merged workspace PR could retire a live ask. Run it from broomva/workspace.

## 0.50.0 — 2026-10-21

### feat(references): the path registry in Rust — `scripts/lib/broomva_paths.rs` (BRO-3265)

`scripts/gen_paths.py` now writes a third reader from `references/paths.toml`: a Rust module (std
only, edition 2024, Unix) that Maestro vendors (BRO-3266), so the Rust Maestro reads `.broomva/` with
the `.control/` fallback from the same table instead of a hand-kept list. It is a port of
`scripts/broomva_paths.py`: the same tables and scopes, the migration rule on disk and in a git tree,
the containment checks, the repo-root rules, `repo_key` (with its own sha256) and the error kinds
(`UnknownName`, `Invalid` for ValueError, `TreeRead`, `Layout`, `Io`; absent is `Ok(None)`). It
carries the table's sha256, is `#![forbid(unsafe_code)]` (Maestro's workspace lints forbid it) and is
formatted as Maestro formats (`max_width = 120`), so a vendored copy passes `cargo fmt --check` and
`cargo clippy -D warnings`. It differs in stated ways: Unix only; with HOME empty the home is
`std::env::home_dir()` and the account-name rule (which only the shell reader's `eval` needs) is not
applied; "searchable" is an lstat of `<folder>/.`; non-UTF-8 paths are refused. Its git calls are
bounded by the 10 s timeout including the pipes, as Python's `communicate(timeout=…)` is; git runs in
its own process group, which a timeout kills, so nothing git left behind keeps the reader's pipe
threads alive (Python closes its pipe ends instead and leaves those processes running).

Two fixes to the Python reader, found while porting: the git top level keeps a trailing space or
`\r` in a folder name (it was `.strip()`ped and newline-translated, so `repo ` or `repo\r` resolved to a
sibling `repo`; the shell reader was already right), and git output is decoded as UTF-8 whatever the
locale, without newline translation.

Parity is checked, not asserted: `tests/test_broomva_paths.py` compiles the module with a small
driver (`tests/fixtures/broomva-paths-rs/main.rs`) and runs the whole suite again with every public
reader call replayed through it, in the same environment, folder and file state, the moment Python
answers (arguments travel as hex bytes, so a NUL or a non-UTF-8 path is carried): 257 calls from 77
of the 102 tests agree, byte for byte, on value or error kind (a layout error also on its message); a
non-UTF-8 path must come back `Invalid` (the stated difference, 4 calls); 10 calls made under a
patched table or a mocked password database are listed as skipped. The ported helpers (pathlib
spelling, `normpath`, `abspath`, `realpath` through links and loops, sha256 across padding
boundaries) are compared directly. Sixteen mutants each remove one guard, and each is killed:
fifteen by the replay (symlinked, file or unsearchable root folder; symlinked or FIFO entry; a
hard-linked owner file; `moved()` without its entry check; a committed symlink as root or entry; a
repo at `$HOME`; a dangling new entry falling back to legacy; runtime state without the root-folder
check; git outliving its deadline through the pipes; a NUL in a root reaching the file system; a top
level losing its trailing space) and one by a Rust-only case (a timeout that leaves git's process
group running). Seven new shared cases hold the review's findings for every reader. `gen_paths.py`
reads and writes UTF-8 whatever the locale (`--check` failed under `LC_ALL=C`), and the Rust template
is ASCII. `--check` and doctor §30 cover the Rust reader like the other two (a stale or missing
reader is a gap; with Python < 3.11 its hash is compared).

## 0.49.0 — 2026-10-20

### feat(references): the path registry — one table of where Broomva state lives (BRO-3216)

Step 3 of the unified-layout ADR (workspace `docs/adrs/2026-10-19-unified-broomva-layout.html`,
decision 2), shipped first by owner decision on 2026-10-20 so that no new reader names `.control/`.
`references/paths.toml` lists every name a Broomva reader uses today, in four tables: `repo.*` under
the git top level a tool operates on (`.broomva/`, legacy `.control/`); `repo_state` (a repo's untracked
runtime files: `audit/`, `leverage-*`), which the ADR moves to `$BROOMVA_HOME/state/repos/<repo>/`
(`<repo>` is the folder name plus 12 hex digits of the sha256 of its real path, so two checkouts
with one name never share state);
`workspace.*`, the repo names under `$BROOMVA_WORKSPACE`; and `machine.*` under `$BROOMVA_HOME`.
`scripts/gen_paths.py` validates the table and fills two templates (`scripts/lib/paths-templates/`)
into `scripts/broomva_paths.py` (Python 3.9+, the Mac's system python) and
`scripts/lib/broomva-paths.sh` (bash 3.2), each carrying the table's sha256; nothing looks the
registry up at run time.

Both readers give the same answers, on disk and inside a git tree: the new location when it exists,
else the legacy one; while a repo has not moved (no legacy-capable name under `.broomva/` yet) a name
with no file resolves under `.control/`, so a writer never splits a ledger, and a `.control/` left
behind after the move draws nothing back. A tree that cannot be read (an unknown revision, no git,
not a repo) is an error (exit 3), never "absent". A repo root is the git top level of the target, or
of `$CLAUDE_PROJECT_DIR`; never the cwd, never an empty target, never `$HOME`; git runs without
`GIT_DIR`, from the nearest real (not symlinked) folder, and "no git" is an error, not "not a repo".
Env roots must be absolute and the workspace is never `$HOME`; `~` and `~/` expand alike in both,
`~user` and a relative `HOME` are refused. Containment, not provenance: a path the readers return
lies inside the repo (`.broomva/` and `.control/` must be real, searchable folders; an entry is a regular
file or a folder, never a symlink (dangling or not), FIFO or device; an owner-written file must have one
link, a check that sees only links that still exist; in a tree, registry paths are
folders or files, never a committed symlink or gitlink: `LayoutError`, exit 3); who wrote a file is not
something a reader can know (`cp -r` makes plain files), so owner-written governance is protected by the
gates and Owner Signature, and doctor reports a name under both roots. Containment holds when checked
(a caller that needs it at use opens with no-follow), and machine-scope names have none. Roots with a
`..` part are refused; env roots and `HOME` are normalized the same way in both readers, and a workspace
not cloned yet resolves as it will once cloned. For the gates (step 2), `OWNER_PATHS` is
the literal owner list; matching a written path against it (case, `..`) stays in the gates. The shell reader's git calls have no
timeout (macOS has no portable `timeout`); the Python reader's have 10 s. Nothing switches to the
registry in this release.

`bstack doctor` §30 fails a reader the generator would not write today (its own `--check` with Python
3.11+, so a hand edit that kept the hash line fails too), a name that does not resolve, a git repo at
`$HOME` (by identity), a name under both roots, a repo that has moved but still holds governance under
`.control/`, `~/.control`, and any repo-scope name at the top of `~/.broomva`, on both the workspace
doctor audits and the one the readers resolve; a check that cannot run is a gap, never an ok.
`tests/broomva-paths.test.sh`: 95 unit cases (shell and Python agreeing on every disk, tree and
environment state, on bash 3.2 and 5) and 13 doctor fixtures; every rule mutation-proven. P20 rounds
1 to 5 found the injection, fail-soft, cwd, state-collision and containment faults this now refuses.

## 0.48.2 — 2026-10-19

### fix(upgrade): the vendored upgrade cleans up after itself, and plugin.json stops lying about the version (BRO-3200)

`bstack_upgrade_vendored` made `tmp` a function local and registered `trap 'rm -rf "$tmp"' EXIT`. The trap
fires when the script exits, after the function has returned, so every upgrade, dry run and failed download
ended with `tmp: unbound variable` and left its temp directory behind. The trap now expands the path when it
is set. `.claude-plugin/plugin.json` had said `0.41.2` since 0.41.2 while VERSION moved on to 0.48.1, so an
install reported two versions at once: on one Mac that read as three copies of bstack at three versions.
plugin.json now matches VERSION, and `bstack release tag` refuses to tag while they disagree.
`tests/upgrade-trap-cleanup.test.sh` runs the failing download offline (a mktemp shim, because macOS
`mktemp -d` ignores TMPDIR) and checks both.

## 0.48.1 — 2026-10-16

### docs(SKILL): decision layer v2 — asks carry what it takes to decide them (BRO-3167)

The ask-ledger paragraph now names the five optional v2 fields (`summary`, `tradeoffs`, `sources`,
`media` on the ask and on each option, `details`), the floor the workspace validator enforces (a summary
once an open ask raised from 2026-10-17 has three or more options or is about a spec or design; a source for every
`docs/specs/` path it names) and where the rubric lives (`.control/asks/DECISION-LAYER.md`). Doc only:
the vendored `scripts/ask_ledger.py` ignores the new keys, so every ledger it validated still validates.

## 0.48.0 — 2026-10-16

### feat(references): every session in scope is driven, owner-started too (BRO-3154)

The owner, 2026-10-16: "consider not only the sessions you/maestro run, but keep control of everything,
consider I also start sessions and those need to be driven too, so the ledgers need to consider the whole
context."

Measured the same day: 26 live sessions in the broomva scope, 13 of them started by the owner and none ever
closed. Under 0.47.0 an `owner` session was only read after 12 h idle and archived "when fully finished", and
nothing drove it there. Non-claude sessions (`other`) were never touched, so 11 sat outside every loop.

- §5: owner sessions are driven with the arc close once they are idle past the overlay's threshold and the
  owner has gone quiet for as long. Orchestrator prompts carry a marker so the owner's clock counts only the
  owner. A personal, financial or client matter is filed nowhere. Two drives with no close are reported once,
  and the session is left alone after that.
- §4, §6: a model session of another provider (Antigravity, Codex) is never prompted. Its worktree decides:
  archive when it is finished (clean, nothing unpushed, landed, and a squash-merged branch is landed only at
  the PR's head), otherwise a claude successor lands or tickets the work.
- §6: an owner session is archived only on the owner's approval of a per-session archive ask, newer than
  the owner's last message. It is asked only after `ARC-STATUS: CLOSED` and 24 h on both clocks; no text
  classifier decides an owner-session archive. Every open item a
  driven session leaves is attached to an initiative, so the fleet proposes work from that ledger.
- §3: the snapshot carries the drive sections (`drive_due`, `other_sessions`) under a documented contract
  (fields, final-state classes, actions, thresholds as overlay inputs), so any orchestrator can copy it.
- The close never orders cleanup: nothing is discarded or deleted, and a shared checkout is touched only
  where the session wrote. One successor runs at a time, labelled with the session it closes. A card that
  can't be read counts as open. The status line is accepted by exact grammar (replayed over 1,681 real final
  messages: all 185 closes kept).

The broomva overlay's implementation is `scripts/session_drive.py` in broomva/workspace: one outcome
classifier and one decision table for both providers, 87 fixtures including a walk of every combination,
and every guard mutation-proved.

## 0.47.0 — 2026-10-15

### feat(references): tiered delegation — computed tiers, spec-backed briefs, agent graphs, raises at any depth (BRO-3118)

Measured on 2026-10-15: of 706 Paseo agents, about 83% ran on Opus (421 Opus 5.5, 166 Opus 5), 6 on Haiku,
and thinking was almost always high or xhigh. All 129 Maestro runs were Claude, nearly all Opus. The §8 model
tier from 0.46.0 was prose: nothing computed it, its model names had gone stale, and nothing carried it to
the agents a delegate starts.

- New `references/delegation.md`: tiers as roles (mechanical · standard · frontier · apex); a deterministic
  assessment from what a brief states; frontier writes the spec, ADR or graph that a standard executor works
  from; agent graphs validated before launch; reviewers pinned at frontier or cross-vendor; economy by tier.
- **Raises are allowed at any depth.** The assessment is a floor, not a cap. An agent that finds the work
  harder than assessed starts a higher-tier agent for that part and writes a `TIER-RAISE:` line. Maestro
  measures raises from transcripts, and the orchestrator re-plans on them.
- §8: the launch tier is computed by the overlay's assessor and carried as a delegation block. Model names
  leave the base: the overlay's ladder holds them.

The broomva overlay's implementation is `scripts/delegation.py` in broomva/workspace. It is fixture-tested
and mutation-proved. Maestro's economy by tier ships in broomva/maestro-paseo.

## 0.46.0 — 2026-10-09

### feat(orchestrator-tick): fleet token economy — burn forecast, dynamic cadence, model tiers, context rollover (BRO-3013)

Measured on 2026-10-09: about 43M input+output tokens and about 17.9B cache-read tokens in 24 h. Most of
it came from long-lived sessions re-reading huge contexts on every turn. team@ went from 0% to 48% of its
7 d window in about 23 h while devteam@ was limited until 10-12, so the fleet was heading for a stretch
with no capacity, and the §7 gates (present utilization only) could not see it.

- §2: the fire period is dynamic. The tick re-sets its own heartbeat from `capacity.cadence`: 2 h, 4 h,
  6 h, or read-only.
- §3: the snapshot adds `capacity` and `sessions` sections.
- §5: driven sessions above 600k context get a successor, not a resume.
- §7: the burn forecast. Per-account 7 d burn rate from 24 h of samples, with a window-average fallback.
  Fleet runway against relief (the earliest 7 d reset). A cadence ladder with launch holds and caps on
  driven sessions. Each tick appends an economy event to `loops/economy`.
- §8: launch briefs carry a model tier: Haiku 4.5 for mechanical work, Sonnet 5 for standard work,
  Opus 5.5 or Fable 5.1 for design, governance and P20.
- §11: context accounting. A `handoff_candidate` above 400k, the orchestrator rolls over above 400k, and
  successors are seeded by a handoff note.

The broomva overlay's implementation is `scripts/fleet_economy.py` in broomva/workspace. It is
fixture-tested and mutation-proved.

## 0.45.1 — 2026-10-09

### fix(hooks): bg-task-stop-guard says when a background subagent is actually done (BRO-2815)

I dogfooded #134 on a real Paseo turn (agent acb1ab0b, session cc0aedf2). The guard blocked the turn-end on a
background subagent, and the session waited in the foreground as told. But its until-loop grepped the
subagent's output file for the token it expected back. That file is the subagent's transcript, and it already
holds the subagent's own prompt, so the loop matched in 2 s. The model then reported a verdict it had not
received; the real one landed 56 s later.

**No grep on that transcript proves a subagent is done.** My first fix proposed `"stop_reason":"end_turn"` as
the completion condition. Cross-review checked it against the 400 most recent of the 2,202 subagent
transcripts under `~/.claude/projects/*/*/subagents/`:
- 60 of the 359 that contain `end_turn` have an earlier one:
  - in 48, a SendMessage resumed the agent after an end_turn;
  - in 7, the agent's own background shell woke it;
  - in 3, the final message was split across two lines;
  - in 2, the agent kept working with no resume.
- 14 never write `end_turn` at all, because they end on a synthetic session-limit message.

The re-prompt now says that a subagent is finished only when its `<task-notification>` for that task id has
been delivered. That notification arrives after a foreground call returns. A transcript grep is a cue to look
again, never proof. The warning about a shell left running behind an ended turn is back.

`tests/bg-task-stop-guard.test.sh` pins the rule, and a 16th mutant that drops it is killed.

## 0.45.0 — 2026-10-09

### feat(hooks): under Paseo, a turn cannot end while the session's own background task is still running (BRO-2815)

The defect: a Paseo session ends its turn on "I'll wait for the background reviewer / CI watch / verify
step" and goes idle. The task finishes, nothing re-invokes the idle session, and the arc sits until a
coordinator nudges it by hand. This happened at least nine times between 2026-10-03 and 10-09, four of them
on 10-09 (SRI arcs 865fdebc, 706569b8, c44b36d8, 046f308f), under briefs that said "wait in the foreground".
The p9 foreground slice (skills#272) covers CI waits only. This hook covers the session's own subagents,
shells and monitors.

`hooks/bg-task-stop-guard.py` is a Stop hook. Under Paseo (`PASEO_AGENT_ID` set), it blocks the stop with
exit 2 when the Stop input's `background_tasks` lists a task of the session's own still in flight. The
re-prompt names each task and says to wait for it in the FOREGROUND now, then act on the result in the same
turn. It suggests a foreground until-loop on the condition the task produces, or a foreground `p9 watch`
re-run for CI. A task meant to outlive the turn (a dev server, a standing monitor) gets one line saying so. TaskStop
is only for a task nothing depends on.

- **What it reads.** Measured on Claude Code 2.1.295: the Stop input carries `background_tasks`, one entry
  per in-flight task with a friendly `type` label. The binary's label map: `shell` (run_in_background Bash,
  and a Monitor watch), `subagent`, `workflow`, `monitor`, `MCP task`, `cloud session`, which are counted;
  `teammate`, `dream`, `auto-mode scan`, `memory import`, which are harness-internal and not counted. An
  unknown label is not counted either. A terminal status is not counted. Fixtures are real captured inputs:
  `tests/fixtures/bg-task-stop-guard/`. There is no promise matcher: bstack#129's guard keyed on the closing
  sentence and stalled at P20 on matcher false positives. The task list is the fact; the prose is not needed.
- **It can never loop, and its caps are the guard's own.** Each task id is blocked on at most once per
  session. A stop can be refused again only when a task the guard has never asked about is in flight, such
  as a shell a subagent left behind. A task the model was asked about and kept (a dev server, a standing
  monitor) is accepted from then on. Two counters back that, mirroring arc-continuation's consecutive and
  lifetime caps:
  - at most 2 blocks per `prompt_id`, which bounds a model that launches a new task on every continuation;
  - at most 20 per session, never reset. The number is generous so that a long-lived coordinator is not
    disarmed after a handful of real strands. Round 2 of review flagged a lifetime cap of 5 for exactly
    that.
  - The guard does not key on `stop_hook_active`. That flag is set after a block by ANY Stop hook, so in
    round 1 of review an arc-continuation block disarmed this guard. That was reproduced.
  - State lives in `$BROOMVA_AUTONOMOUS_HOME/bg-task-guard/<sid>.json`, separate from arc-continuation's
    budget.
  - Every BLOCK, and the first CAP of each non-empty prompt id, appends a line to
    `$BROOMVA_AUTONOMOUS_HOME/bg-task-guard.jsonl`.
- **Never outside Paseo.** With `PASEO_AGENT_ID` unset or empty, every stop is allowed. There, a finished
  task re-invokes the session. "Paseo" means the env var: a `claude -p` started from inside a Paseo session
  inherits it and is guarded too. `BSTACK_BG_TASK_GUARD=0` opts out. It fails open on any parse or I/O
  error, and on a Claude Code that sends no `background_tasks`.
- **Live run.** A real `claude -p` session under `PASEO_AGENT_ID` launched a background subagent and ended on
  "Reviewer launched; I will wait for its notification."
  - The hook blocked it.
  - The model first tried `sleep 45`, which the harness refused. It then polled the subagent's output file
    in foreground until-loops.
  - It finished the same turn with the reviewer's result: "its output was `VERDICT-8`".
  - In an earlier run, the subagent had left its own work running in a background shell, so its output file
    showed an ended turn before the result existed. The re-prompt now says a subagent is done when its
    notification arrives, and that leftover shell is a new task the guard blocks on.

Tests: `tests/bg-task-stop-guard.test.sh` runs 40 cases through the registered `hooks.json` command, and
kills 15 of 15 mutants:
- the Paseo gate, the exit code, the type filter, the in-flight list, the terminal filter;
- per-task dedupe, both ways, and the no-id key;
- obeying another hook's `stop_hook_active`;
- CAP log spam, the per-prompt cap, the lifetime cap, the opt-out, fail-open, and the registration.

`tests/hook-python-isolation.test.sh` drives the hook on a blocking Stop, so removing its `-I` is killed
dynamically as well as statically.

## 0.44.1 — 2026-10-09

### docs(references): orchestrator-tick — one base protocol for every standing orchestrator (BRO-2942)

`references/orchestrator-tick.md` is the scope-neutral base that every orchestrator inherits. Each orchestrator's
overlay, at `<repo>/.broomva/loops/prompts/<id>.md`, keeps only its scope, its sources and its tier assignments.
Its snapshot script, at `<repo>/.broomva/loops/checks/<id>.sh`, gathers a tick's facts in one read-only run.

The base covers:
- the tick contract: the ticks.jsonl pair, and a guarded atomic state write;
- cadence tiers: every fire, hourly, 4-hourly and daily, each with a recorded `last_run`;
- a budget of fewer than 15 tool calls a tick;
- a registry-based census;
- session handling, the close-out rule and the archive cascade;
- disk and usage guards;
- Maestro-card launches, with the `ARC-STATUS` line;
- a backlog state machine, a daily upkeep tier, rollover, and a report ending in `## Decided` / `## Ask`.

It encodes six facts measured on the broomva coordinator between 2026-10-08 and 2026-10-09:
- `list_agents` showed 6 of 34 live agents.
- Archiving an agent cascades to the agents labelled with it as `paseo.parent-agent-id`.
- Finish notices from idle sessions get lost.
- An empty `state.yaml` parsed as `None` and passed a parse-only guard.
- The owner's close-out rule (2026-10-08).
- Maestro reads asks from worktrees as well as from `origin/main`.

Documentation only. No hook, script or default changes.

## 0.44.0 — 2026-10-08

### feat(hooks): session-loops — a session's crons land on the loops/session stream (BRO-2932)

Loop layer P3 (spec: broomva/workspace `docs/specs/2026-10-07-unified-loop-layer.html`
§5). A Claude Code session cron lives only in its session's memory. On 10-06 the
coordinator's cron 42152ef6 died with its session, and about 30 h passed before anyone
noticed. Nothing on disk had ever said the cron existed.

- New hook `hooks/session-loops-hook.py`, wired by default on four events. It appends
  to `<BROOMVA_HOME>/ledger/loops/session.jsonl` (default `~/.broomva`) in the
  BRO-2909 envelope, so Maestro's session adapter can judge ORPHANED and EXPIRING:
  - PostToolUse `CronCreate|CronDelete` → `loop.session.cron_created` /
    `cron_deleted` with `via: CronCreate|CronDelete`.
  - Stop → diffs `session_crons` against a per-session cache
    (`<BROOMVA_HOME>/cache/session-loops/<sid>.json`). It writes only when the set
    changed: `cron_created` / `cron_deleted` with `via: snapshot` for what no
    PostToolUse saw (an expiry, a deletion the hook missed), then
    `loop.session.snapshot`. A cron found before any snapshot of the session was
    recorded is marked `created_at_lower_bound: true`. A one-shot (ScheduleWakeup's,
    new on every turn of a self-paced `/loop`) appears in the snapshot only, with
    no created/deleted pair of its own; its fire is still correlated.
  - UserPromptSubmit → `loop.run.started` when the prompt equals a cached cron's
    prompt. A cron fire carries no origin field, so equality is the correlation.
  - SessionEnd → `loop.session.ended`, then the cache is removed and caches older
    than 8 days are pruned.
- The fields are as §5 specifies: subject `loop:cc/<sid>/<cronId>`, or `session:<sid>`
  for a snapshot or an end; refs `{session, agent}`; actor `agent:<PASEO_AGENT_ID>`,
  else `hook:session-loops`; data `pid` (`CLAUDE_PID`), `cwd`, `cron`, `recurring`,
  `prompt_sha256`, `prompt_head`.
- **No prompt text beyond a 120-character head.** The head becomes `[redacted]` if the
  *whole* prompt matches one of the writer's secret patterns. Matching on the whole
  prompt matters because a secret cut at character 120 would no longer match. Under
  a Stimulus/SRI checkout (the BRO-2089 roots, worktrees resolved through git) the
  record says `scope: sri` and carries no head at all.
- **Silent where it has nothing to say.** A session that never had a cron writes no
  line and creates no cache file. A Stop whose cron set is unchanged compares one
  digest and exits.
- **Never blocks.** Every path exits 0; an error is one stderr line. The hooks.json
  command ends `|| true`. The hook sets its own 3 s deadline (SIGALRM), under
  hooks.json's 5 s timeout, because the writer's flock has no timeout and one stream
  lock is shared by every session on the machine. The deadline raises rather than
  exits, so the cache is still saved and an event written before it is never
  written twice.
- **Fails closed on SRI.** When git cannot answer (it is missing or timed out), the cwd
  counts as SRI for that call, and the answer is not cached. A relative
  `BROOMVA_HOME`, which the writer refuses, writes nothing, not even a cache inside
  the session's repo.
- **Budget, measured over 100 Stop events each** (the hooks.json command under `sh -c`,
  on an M-series Mac shared with other agents; the bare-interpreter row is the floor
  on that load):

  | Stop event | p95 |
  |---|---|
  | bare `python3 -I -c pass` | 29.7 ms |
  | session that never had a cron | 38.3 ms |
  | one cron, unchanged | 34.8 ms |
  | self-paced `/loop` (new one-shot every turn; one append) | 44.4 ms |
  | recurring set changes every turn (three fsync'd appends) | 50.2 ms |
- `scripts/broomva_home.py` is vendored byte-identical from
  broomva/workspace@71d3e647e (BRO-2917). `tests/session-loops-hook.test.sh` pins it
  by sha256, as BRO-2918 pinned `ask_ledger.py`. Importing the workspace checkout's
  copy would make every write depend on whichever branch that checkout is on.

Tests: `tests/session-loops-hook.test.sh` (59 checks) replays payloads captured from a
real interactive 2.1.280 session (`tests/fixtures/session-loops/`: CronCreate, one
cron fire, CronDelete, /exit). It also covers:

- the Stop-only diff, one-shots, and shared-prompt candidates;
- secret redaction, including a secret cut at character 120;
- SRI scope, including git being unavailable;
- a corrupt cache, a relative home, an unwritable home, and a held stream lock;
- the sha256 pin on the vendored writer.

Reverting any of the P20 round-1 fixes turns its test red (7 of 7 mutants killed).
`broomva_home.py verify` passes over every stream the tests write.
`tests/hook-python-isolation.test.sh` drives all four registrations, and the mutation
suite kills a missing `-I` on each one.

## 0.43.1 — 2026-10-08

### fix(ask_ledger): resync the vendored stamp block to broomva/workspace@580c2059f (BRO-2925)

0.43.0 vendored the stamp logic from workspace's ac84dd58e plus two local fixes.
Its source, broomva/workspace#932, then went through three more review rounds
before merging as 580c2059f. This copies the drifted functions back, so each
vendored function is byte-identical to that commit:

- **Partial-miss refusal.** `missing = targets - set(stamped)` refuses the whole
  ledger when any targeted ask's line cannot be found. Before, it stamped the rest
  and exited 0.
- **One `_locked_rw` helper** for the lock, in place of the inline flock.
- **Corrected refusal text** ("a string or null origin").

Tests: the racing two-thread lock test is replaced by deterministic ones. The lock
holder appends an ask before releasing, and a shared-lock holder blocks the writer,
so a read before the lock, `LOCK_SH`, or no lock each fail. A partial-miss refusal
test is added, and the sha256 pin is updated to the new block. 132 pass. The hook's
own test passes 8/8: stamp's refusal still never blocks an edit.

## 0.43.0 — 2026-10-07

### feat(hooks): ask-origin-stamp — every ask names its asker at write time (BRO-2918)

`ask_ledger.py` has had `stamp_origin()`/`stamp` since BRO-2179's follow-up, but
nothing called it when an ask was actually written: of 51 ledgers on
broomva/workspace main, only 1 carried an `origin:` block, and Maestro's answer
router filed 6 of 14 answers as brand-new "Act on your answer" sessions for the
reason "No session is named as the one that asked".

- New PostToolUse hook `scripts/ask-origin-stamp-hook.sh`, wired by default: runs
  `ask_ledger.py stamp` on every Write/Edit/MultiEdit of a `.control/asks/*.yaml`
  file. Two bash-only filters (a `PASEO_AGENT_ID` check, then a substring check for
  `.control/asks/*.yaml` in the raw tool-call JSON) run before any subprocess is
  spawned, because this plugin loads at personal scope and the hook otherwise
  fires on every Write/Edit/MultiEdit in every session, every repo. Never
  blocks: PostToolUse exit codes gate nothing regardless, but `stamp`'s own
  stderr (including a refusal — see below) is let through to the operator
  rather than discarded; the triggering edit is never touched either way.
- Backported `stamp_origin()`/`_strip_origin_blocks()`/the `stamp` CLI subcommand
  into bstack's own bundled `scripts/ask_ledger.py` (previously missing — bstack's
  copy had drifted well behind broomva/workspace's), so the hook has a working
  `stamp` regardless of which repo it runs in: it always shells out to THIS copy
  via `${CLAUDE_PLUGIN_ROOT}`, never a workspace-local one.
- Fixed a latent bug in `stamp --force`, found while testing: it inserted a
  SECOND `origin:` block instead of replacing the first. PyYAML keeps the LAST
  duplicate mapping key, and the new block landed closer to `id:` than the old
  one, so `load()` kept returning the ORIGINAL agent_id — force silently no-opped
  from every reader's side. `_strip_origin_blocks()` removes the old block first,
  scoped by indent so an ask's own `options: [{id: ...}]` entries can't be
  mistaken for the ask's own id line. Round 2 (ported from broomva/workspace
  PR #932) found `_strip_origin_blocks` was still wrong in six shapes — flow
  style, a trailing comment on the `origin:` line, options sorted after
  `origin:`, mixed key orders across asks — any of which could stamp one ask
  while silently deleting another's origin. `stamp` now parses its own
  write-back with a strict (no-duplicate-key) loader and writes only if the
  result equals the old ledger with exactly the targeted asks' origins
  changed; otherwise it raises `LedgerError` and writes nothing. Plain `stamp`
  (no `--force`) now also replaces an origin lacking `agent_id` — only that key
  is routable (Maestro's router reads it, not `agentId`) — so a prior
  partial/malformed stamp self-heals on the next write instead of looking
  "already stamped" forever.
- `import yaml` now falls back to appending the user site-packages directory on
  `ImportError`, matching `leverage-sensor.py`'s existing pattern, so the hook can
  invoke `ask_ledger.py` under `python3 -I` (BRO-2652 isolation) without needing a
  dedicated venv.

## 0.42.0 — 2026-09-29

### feat(sensor): a context ledger — what injected context costs, and whether anything uses it (shadow)

The owner asked whether the context that bstack and its neighbours inject changes
behaviour enough to pay for its tokens: the role-x intake, the ctx-core board brief,
the memory index, and the SessionStart hooks. This release answers the first half,
Layer 1: a measurement read from transcript structure. Layer 2, a causal ablation
harness, is being built separately in broomva/skills.

`leverage-sensor.py` now writes a `context_ledger` block into `leverage-state.json`
and `leverage-metrics.jsonl`. It is shadow: it is measured but never graded, never
ranked `worst`, and it emits no actuator.

As with m1–m6, every number comes from transcript structure (h ⟂ U). The sources are
the attachment records Claude Code writes and the structured fields of `tool_use`
inputs. No assistant text or thinking is read, and no prose field of a tool input is
read either: an Agent prompt, a Write body, a Grep pattern, a Skill's free text.

- **Bytes by source, per session and per turn**, reported as median and p90. Tokens
  are estimated as bytes/4 and labelled as an estimate.
  - Hook output is keyed by event and source tag: `role-x-intake`, `ctx-core-board`,
    `self-improvement-loop` and `auth-preflight`, falling back to the hook's script
    name. This covers SessionStart and UserPromptSubmit stdout, JSON
    `additionalContext`, and a hook's block `reason`. It is billed without Claude
    Code's per-record wrapper.
  - CLAUDE.md, MEMORY.md and nested CLAUDE.md files are read from the `instructions`
    and `nested_memory` attachments, which carry their full text. When neither is
    present, `memory_observable` is false; it is never reported as zero.
  - Harness listings (skills, MCP instructions, agents, deferred tools) are billed
    from `rendered` minus its tags when present, so they include the harness's own
    header lines and notices such as "MCP servers need auth". Otherwise they are
    billed from the listing field.
  - Other shown attachment types are listed under `unattributed_visible`, and types
    the ledger does not know under `unknown_visible`.
  - Subagent transcripts are measured in their own `subagents` block. That covers
    `<session>/subagents/*.jsonl` and workflow `agent-*.jsonl` files.
- **Each injection is billed once.**
  - `hook_success` carries plain output in both `content` and `stdout`; only `content`
    is counted.
  - JSON output is written twice, once in the hook's stdout and again as a
    `hook_additional_context` record, and the two share no id. The halves are paired
    within one turn, by event and text, one pair per hook. The pair is billed under
    the half that names the hook's command.
  - Stop and PreToolUse stdout never reaches the model. It goes to `not_injected`.
  - Fork copies (records marked `forkedFrom`) are skipped: the parent already billed
    them. They still mark the fork as "pointed" for the reflex split.
- **Pointer follow-through.** Pointers are KG entity paths, `docs/specs/` files, ctx
  board session and agent ids, and MEMORY.md links. MEMORY.md's naming template is
  not a specs pointer. One (session, pointer) pair counts as followed when a later
  tool call in the same session used it:
  - a Read or Grep of the path;
  - a shell read of it;
  - `kg load` naming it; a one-word slug must be named with its type;
  - an MCP id field naming it;
  - `ctx board`.

  **Shell reads count** because this harness reads with Bash: on 2026-09-30 none of the
  18 followed KG pointers was opened with the Read tool. All were `cat`/`sed`/`head`/
  `grep` reads of explicit paths. They are found by the sensor's own
  `bash_read_targets`, the detector m5 is graded with, so a fix to how a shell read is
  recognized reaches both.

  That detector's known over-counts are listed in the module, and all of them land in
  `followed` but not in `followed_tools_only`, the strict figure without shell reads:
  - it does not respect quotes: a read verb starting a line of a commit message or
    heredoc counts;
  - a grep pattern that is itself a path counts;
  - `git diff`/`git log -- path`, `wc` and `md5sum` count;
  - it does not know comments: `make test  # later; cat <path>` counts the `cat`.
- **m5's shell-read detector is fixed in two places.** Review found both through the
  ledger, which shares it:
  - `sed -i` (an in-place write) is no longer a read;
  - `git cat-file -e/-t/-s` (an existence, type or size check) is no longer a read. It
    had scored one session's "did my PR land?" check as a KG follow-through.

  Both make m5 more conservative. On the live window m5 is unchanged (0.54, 49
  sessions), and so is every other graded metric. `tests/kg-bash-read-detection.test.sh`
  gains the cases:
  - `sed -i`, `-ni`, `-i.bak` and `--in-place` must miss;
  - `git cat-file -e/-t/-s` must miss;
  - `grep -i`, `sed --silent` and `git cat-file -p` must still count.

  The detector's known under-counts are listed too: a path in a shell or loop variable,
  and a read behind a shell keyword or wrapper (`do cat …`, `timeout 5 cat …`).

  `kg load` and `ctx board` are found by the program a segment actually runs. The
  command is shlex-split with quotes respected, and shell keywords such as `do`/`then`
  are skipped. Two things are dropped, both under-counts:
  - everything from a heredoc on;
  - everything from a `#`-prefixed token to its newline, so a comment naming an entity
    is not a query for it. That includes a quoted `"#x"` argument, and a comment
    ending in a backslash, which takes the next line with it.

  Opened means opened, not used: every role-x entry carries its core_claim inline, so an
  unopened pointer may still have been used. The block
  reports rates per source and per entity type, self-directed opens, and parent
  pointers opened only by the session's own subagents. A fork's opens of pointers it
  inherited from its parent's copied history are counted separately, not as
  self-directed.
- **Retrieval reflexes.** The share of sessions that read the KG, docs/specs or
  memory, or ran deep research, split by whether an injection pointed there. The
  split is observational, and the block says so.
- **Headline shadow rows**, all at L2:
  - `cl1_injected_bytes_per_session_p50`. Mostly the session-start load, and main
    sessions only.
  - `cl2_kg_pointer_follow_through_rate`
  - `cl3_retrieval_reflex_session_rate`

  The template adds them with `status: shadow` and no target. A shadow row with no
  target is a calibration measurement, not a stood-down shield, so the SessionStart
  brief leaves it out (`shadow_notes(brief=True)`). The value is then never injected
  into the context of the agent it measures. Operators see it in the human view, the
  JSON and doctor.
- **Liveness, with no tuned threshold.**
  - **`blind`:** files were read and no byte was billed, or no record parsed. A file of
    lines that parse to something other than an object counts as no record. The reason
    names what was read, and claims a schema change only when sessions of its own were
    read.
  - **`partial`, and no headline stored:**
    - a record of a billed type that Claude Code's `rendered` field says the model
      was shown billed nothing;
    - part of a billed record is unreadable;
    - hook output names no event;
    - a file parsed to no record;
    - the time budget ran out. `main()` gives the ledger 12s, or what is left of 20s
    since the sensor process started, whichever is smaller, so a slow m1–m6 cannot
    push the run past the hook's 25s. A library caller that passes no start time gets
    the plain 12s cap.
  - **Subagents:** the subagent block keeps its own status.
  - **Not detected: a renamed or new attachment type.** The format is undocumented and
    changes, and no fixed rule over it avoids both false alarms and silent misses. Such
    a type is reported as data, and doctor says renames go undetected.
    `drift_check_coverage` reports the share of injection-bearing records that carry
    `rendered`: 84% on the owner's window.

  While this was built, the `rendered` check caught a real miss: 10 harness deltas
  that carried only an auth notice were billed 0 bytes.
- **Doctor §29** fails on a dead ledger and never on a value (BRO-1696). These are
  gaps:
  - `blind`;
  - `partial`;
  - `error`: the ledger raised; m1–m6 still compute;
  - `live` with every headline value null;
  - a dead subagent block;
  - an unknown status, or an unreadable block.

  It also prints the drift-check coverage and the renames disclaimer.

  A state with no ledger block is info, like §27's deployment advisories, and the
  message names both possible causes:
  - the state was written before this install was upgraded, and the next Stop run past
    the 6h throttle adds the block;
  - the Stop hook runs an older bstack install, which needs upgrading.

  Doctor cannot tell which install the Stop hook runs. File times cannot settle it: a
  tarball keeps commit-time mtimes, and an upgrade re-stamps files. So it does not
  guess. A state older than 7 days is info too.
- **`scripts/context_ledger.py` is inside the L3 perimeter**, beside the sensors it
  runs in (BRO-1707): an edit to it is an L3 governance mutation.

Measured on the owner's workspace over the last 7 days (2026-09-30T05:16Z): 91 main
transcripts, 563 turns, and 157 subagent transcripts. 19,899 fork-copied records were
skipped.

| Source | Events | Median/event | Share |
|---|---:|---:|---:|
| role-x intake (UserPromptSubmit) | 881 | 3.2 KB | 23.8% |
| skill listing | 122 | 30.3 KB | 21.7% |
| CLAUDE.md (+ nested) | 135 | 22.7 KB | 20.6% |
| MEMORY.md | 127 | 20.7 KB | 18.6% |
| deferred-tools + MCP + agent listings | 344 | 2.9–10.9 KB | 14.7% |
| every SessionStart hook together | 359 | 0.1–0.8 KB | 0.6% |

**Main sessions**
- **Injected:** 14.7 MB (~3.68M tokens, estimated). Memory 39%, harness 36%, hooks 24%.
- **Per session:** median 106.7 KB, p90 250.6 KB.
- **Per turn:** median 5.0 KB (mostly role-x), p90 100.5 KB (the session-start turn).

**Subagents** inject another 15.0 MB, made of harness listings and memory. Their
injections carry no hook output.

**KG follow-through**
- **Overall:** 18 of 2,566 pointers were followed (0.70%).
- **Without shell reads:** 0 of 2,566.
- **role-x:** 16 of 2,397. **CLAUDE.md:** 3 of 166.
- **Opened only by the session's own subagents:** 2 more.
- **By entity type:** persona 3/602, pattern 6/1,019, concept 6/695, tool 3/208.
- **Self-directed:** 84% of the 139 KG entities opened were never injected.

**Other pointers**
- **MEMORY.md links:** 33 of 13,560 followed; 2 without shell reads.
- **ctx:** 0/9.
- **specs:** no real pointer was injected.

**Reflexes**
- **Any reflex:** 58% of sessions.
- **KG:** 46/88 pointed vs 0/3 unpointed. The 3 unpointed sessions are near-idle, so
  this is not an effect size.

**Reconciled with the 2026-09-29 baseline** (1,508 role-x firings, 87 sessions, 2,850
slugs, 49 opened = 1.7%). The baseline's method, run on the current window, gives
1,511 firings, 87 sessions, 2,853 pairs and 48 opened (1.68%). The ledger's 0.67% for
role-x comes from two corrections:

- **Fork copies.** 630 of those firings are copies re-counted from 7 forked session
  files. Without them there are 881 firings and 2,397 role-x pairs, of which 38 are
  opened by the loose rule (1.59%).
- **Stricter open detection.** The loose rule counts a path appearing anywhere in any
  tool input, at any time. That includes `git add` or commit of the entity, Edit
  targets, Linear descriptions, Agent prompts, existence checks, and reads before the
  injection. The ledger counts reads after the injection only, which leaves 16 of
  2,397.

  3 real reads go through a loop variable and are missed, so the true figure is about
  19 of 2,397. The conclusion is unchanged.

The baseline's ~3,735 chars/turn is a per-firing figure (the mean is 3,872). There
are more firings than turns because task notifications fire UserPromptSubmit inside a
turn.

### Notes

- **m5 is blind to `kg.py load` run through Bash.** m5 is unchanged here. The ledger
  counts it, so its KG reflex and m5 can differ.
- **Cost:** the Stop run goes from 1.5s to about 5s over 378 MB of main and 143 MB of
  subagent transcripts. The ledger is capped at 12s of the 25s timeout and reports
  `partial` if it hits the cap. `--brief` and `--closure` runs with `--no-store`
  skip the ledger, which covers the SessionStart path.
- **The ledger is a separate file,** `scripts/context_ledger.py`. It is loaded by path,
  because the hooks run the sensor under `python3 -I` (BRO-2652). It is stdlib only.
- **Review history.** P20 ran three rounds (B+C, all 5–6/10). The continuation review
  then returned STRUCTURAL: delete the justification. This release is the reshaped
  artifact:
  - rename detection was dropped for a disclaimer;
  - the liveness checks are threshold-free;
  - the ledger's own shell reader was cut in favour of m5's detector, which is fixed
    for `sed -i` and existence checks.
- **No BRO ticket.** The Broomva Linear MCP was unauthenticated in the authoring
  session.
- **Tests:** `tests/context-ledger.test.sh` runs 116 unittest cases:
  - every source, both dedups, and twin pairing (order, batched, cross-turn);
  - follow-through true positives and true negatives, shell reads and the strict
    figure;
  - the detector's known over-counts, pinned;
  - `kg load` and `ctx board` inside prose;
  - a no-prose invariance check with a positive control;
  - every liveness state, malformed and unparseable files, a vanished file;
  - the L3 perimeter;
  - subagents and workflow agents;
  - the cached brief, and the CLI under `-I`;
  - doctor §29 in every state.

  It also runs a 67-mutant proof over the ledger, the sensor and doctor §29. Each
  mutant must fail its named test by assertion, after a positive control on an
  unmutated copy. The first mutant bills `stdout` on top of `content`, and the byte
  test goes red.

## 0.41.2 — 2026-09-28

### fix(security): hooks start Python isolated, so a module in the session's repo cannot replace the standard library (BRO-2652)

Every bstack hook runs with the session's cwd, which is whatever repository the session
is in. `python3 -` and `python3 -c` put that directory first on `sys.path`, and
`python3 FILE` puts FILE's directory there. A `json.py`, `re.py` or `argparse.py` merged
into the repo therefore replaced the standard library module and ran as code each time
a hook fired, and the hook still exited 0. v0.41.1 fixed this in `l3-rate-gate.sh` and
`compute-lambda.sh`. This release fixes the hooks.

Measured on 0.41.1 with a planted `json.py` that writes a marker and raises
`SystemExit(0)`, so it removes the decision without an error:

- `control-gate-hook.sh`, the P2 gate that `bstack bootstrap` deploys, allowed
  `git push --force origin main`. Exit 2 became exit 0.
- `arc-continuation-hook.sh` stopped blocking a stalled arc and a handback with no ask.
  `autonomous-posture-hook.sh` stopped starting the arc, and the conversation bridge
  stopped writing its stamp.

The `python3 FILE` sites (test-lock and both leverage sensors) read from the plugin's own
`scripts/` directory, not the session's repo. A module planted there or on `PYTHONPATH`
made test-lock stop blocking edits to a locked test, and blanked the SessionStart brief.
They are isolated as defense in depth.

- **`python3 -I` at 13 sites.** That is every python call reachable from
  `hooks/hooks.json` or from a workspace hook `bstack bootstrap` deploys. `-I` leaves the
  cwd, the script's directory, `PYTHONPATH` and the user site off `sys.path`:
  - `arc-continuation-hook.sh` (4 sites), `autonomous-posture-hook.sh`,
    `autonomous-arc.sh`
  - `test-lock-hook.sh`, `knowledge-wakeup-hook.sh` (both sensors), and the Stop
    `leverage-sensor.py` command in `hooks/hooks.json`
  - `control-gate-hook.sh`, and in `conversation-bridge-hook.sh` both the fallback
    stamp writer and the workspace's own `scripts/conversation-history.py`. That
    script's directory is the workspace's `scripts/`, where a NEW `json.py` matches no
    merge-gate rule even though an edit to the script itself would.
- **The hooks bstack installs rather than ships are isolated too (9 more sites).**
  `scripts/postinstall.sh` writes its own `control-gate-hook.sh`, `regression-gate-hook.sh`
  and pre-commit hook from heredocs. All 8 python calls there now carry `-I`, and the
  gate's YAML evaluator appends the user site for PyYAML. Measured before the fix: that
  generated gate allowed a force-push to main with a `json.py` in the cwd. After the
  fix it blocks, on both the fallback path and the YAML-policy path, and no plant runs.
  The non-plugin Stop hook in `assets/templates/settings.json.multi-layer-hooks.snippet`
  ran `leverage-sensor.py` through its shebang. It now runs through `python3 -I`. The
  hook dedup (`base()`) still resolves it to `leverage-sensor.py`.
- **The bridge no longer resolves bookkeeping from the session's own repo.** The first
  candidate used to be `$REPO_ROOT/skills/bookkeeping/scripts/bookkeeping.py`. A merged
  PR that ADDED that file matched no merge-gate rule, and then ran on every Stop,
  with or without `-I`. Only the global skill installs are tried now.
- **`test_lock.py` loads `git_env_policy.py` by file path** when run as a script. Under
  `-I` its directory is no longer on `sys.path`, so the import would have failed and the
  hook would have stopped blocking. Nothing is added back to `sys.path`.
- **The leverage sensors re-add the user site for PyYAML only, and at the end.** `-I`
  hides a PyYAML installed with `pip install --user`. On `ImportError` the sensors append
  `site.getusersitepackages()` to `sys.path`, so the standard library and the
  interpreter's own site-packages still come first. Without this the policy file would
  read as empty, and the ship sensor would record the default window.
- **Not isolated, on purpose:** `conversation-bridge-hook.sh` still runs
  `python3 "$BOOKKEEPING"` without `-I`. `bookkeeping.py` inserts its own directory
  first on `sys.path` itself, so `-I` would not isolate it, and it would hide the
  user-site packages it imports. `tests/hook_python_sites.py` lists it with this reason.
- **Side effect:** `-I` also ignores `PYTHON*` variables such as `PYTHONIOENCODING` and
  `PYTHONUTF8` in these hooks. With a C or POSIX locale, Python still switches to UTF-8
  on its own.
- **Tests:**
  - `tests/hook-python-isolation.test.sh` drives the real hooks through
    `hooks/hooks.json` in a scratch repo. There are 16 events, and each baseline must show
    its decision: blocks, allows, the brief, the stored state.
  - It then plants 76 candidate modules in the cwd, in the plugin's script
    directories and on `PYTHONPATH`. Output, exit code and resulting state must be
    identical, and no marker may appear.
  - Positive controls prove each of the three vectors runs a plant without `-I`.
  - A static check lists every python site a hook can reach, and every site in the hook
    bodies a generator writes or a settings snippet merges, and fails on any site without
    `-I`. It sees `python3`, `python3.X`, `/usr/bin/python3`, `"$PY"`/`${PYTHON_BIN}`,
    `python3 <<EOF` and a `.py` run through its shebang. Fixture self-tests cover each
    spelling in both polarities.
  - `tests/hook-python-isolation-mutation.test.sh` removes `-I` from one site at a
    time and requires RED from both the event run and the static check. It also reverts
    the sibling load and each sensor's user-site re-add. The 9 generated sites (no hook
    event reaches them before an install) must turn the static check RED. 25 of 25
    mutants are killed locally. The two user-site mutants are skipped on a runner where
    PyYAML already imports under `-I`, because there is nothing to re-add there, so CI
    may report 23.
- **Action required for existing workspaces.** `bstack bootstrap` and `bstack repair`
  keep a hook script that already exists ("[keep] existing — preserved"). A workspace
  bootstrapped on 0.41.1 or earlier therefore keeps its un-isolated
  `scripts/control-gate-hook.sh` and `scripts/conversation-bridge-hook.sh`. Diff those
  two files against this release's templates, and re-copy them. For each file:
  `diff <workspace>/scripts/X "$BSTACK_REPO/scripts/X"`.
- **Still open:**
  - Python calls in commands a person runs, such as `doctor.sh`, `bootstrap.sh`,
    `repair.sh` and the `bin/` shims, still use bare `python3 -` or `python3 -c`. They
    are not hooks and run only on request, but the class is the same.
  - `postinstall.sh` is a second writer of `control-gate-hook.sh`, and it still carries
    that file's older command-length exemption. It should copy the canonical script.
  - The bridge still runs the session repo's own `scripts/conversation-history.py` when
    one exists (by design, "prefer a richer bridge"). Gating a NEW executable file in a
    governed repo belongs to the merge gate.
  - All three are tracked separately.

## 0.41.1 — 2026-09-28

### fix(security): the L3 rate gate reads its config as data, and the stability workflow stops running the PR's code (BRO-2651)

`scripts/l3-rate-gate.sh` built shell text from `.control/rcs-parameters.toml` and ran it
with `eval`. A pattern of `"$(cmd)"` or a `tau_a` of `"86400; cmd"` ran `cmd`. The
`stability-check` workflow runs the gate on the PR head, so a PR that changed one value in
a data file could run commands on the runner, including a self-hosted one.

**Scope of the claim.** A `pull_request` workflow runs the YAML from the PR itself, before
any review. So anyone who can push a same-repo branch, or whose fork PR is approved to
run, can still edit the workflow and run code on its runner. CODEOWNERS and
`require_human` gate the merge, not that first run.

This release closes the routes that do not look like code: a config value, a committed
Python module, or a vendored bstack. What remains is an edit to `.github/workflows/`,
which is visible in the diff. The controls that act before the run are the repository's
fork-PR approval setting and keeping untrusted PRs off self-hosted runners. This is
defense in depth, not a sandbox for the self-hosted pool.

- **`l3-rate-gate.sh`**: no `eval`. Python reads the TOML, validates every value, and prints
  `KEY<TAB>VALUE` records. Bash assigns them with plain assignments, re-checks the numeric
  ones, and refuses unknown keys.
  - Patterns must be non-empty strings with no control characters, so a newline cannot
    forge a record. At most 256.
  - `tau_a` must be a number from 1 to 31536000 seconds, and `correction_budget` an
    integer from 0 to 1000.
- **`python3 -I`** in `l3-rate-gate.sh` and `compute-lambda.sh`. `python3 -` put the
  current directory first on `sys.path`, and in CI that directory is the PR checkout, so a
  committed `tomllib.py` or `math.py` replaced the standard library and ran. Both steps
  still exited 0.
- **Malformed config now fails CLOSED** with exit 2 (the code the header already
  reserved), even under `--warn-only`. The message names the key. Before, it was replaced
  by the defaults in silence.
- `TAU_A_L3` and `L3_PATHS` are reset before the read, like `CORRECTION_BUDGET` already
  was, so an ambient `TAU_A_L3=5` cannot shrink the window when the config omits `tau_a`.
- `--window` must be numeric and at most one year. `--json` escapes the patterns. A
  pattern beginning with `--` reaches `grep` as a path, not an option.
- With no TOML parser (Python < 3.11 and no `tomli`), the defaults apply as before, now
  with a warning, because nothing was read. Under `-I`, a `tomli` installed with
  `pip install --user` is not found. Install it into the interpreter's own site-packages.
- **`gh-workflow-l3-stability.yml.template`**:
  - bstack is always cloned from GitHub. It is never read from `.agents/skills/bstack` in
    the checkout (the PR head). A vendored copy from the base commit was also rejected:
    nothing checks its version, so a stale copy would keep running the `eval` this release
    removes.
  - The clone follows the default branch and is not pinned. That is a deliberate choice:
    it is how every installed copy received this fix without action. The cost is that
    whatever is on `broomva/bstack` main runs on every consumer's runner, and a consumer's
    required check can change result with no change on their side. A repo that wants a
    pin can clone a tag at or after `v0.41.1` and verify the checked-out SHA.
  - Step output reaches `github-script` through `env:`. It had been pasted into a
    JavaScript template literal, where a backtick or `${...}` in a config value ran as
    JavaScript.
  - The report's code fences are longer than any backtick run in the output.
  - The `$GITHUB_OUTPUT` heredoc delimiter is random per run, so an output line reading
    `EOF` cannot forge `status=`.
  - A rate-gate status other than 0 or 1 (unreadable config, crash, missing script, empty)
    fails the check.
- **Tests**:
  - `tests/l3-rate-gate.test.sh`, 18 → 76 cases:
    - five payloads, each with a positive control proving it runs under the old `eval`
      shape, plus a carried-verbatim check;
    - shadow `tomllib.py`/`math.py` for both scripts, with a control proving each loads
      under plain `python3 -`;
    - hostile reader output, driven through a `python3` shim, for the shell-side checks;
    - fourteen malformed configs that must name the key they refuse;
    - benign-equivalence cases.
  - `tests/l3-stability-workflow.test.sh` (new) **executes** the template's steps. It
    substitutes `${{ }}` the way GitHub does, runs bash steps with the runner's
    `-eo pipefail` and the github-script body under node, and runs the install step
    inside a fake PR checkout with a stub `git`. It includes mutants that put the old
    sinks back to prove the harness sees them.
  - `tests/workflow-injection-safety.test.sh` now scans `script:` blocks and
    `assets/templates/gh-workflow-*.yml.template`.

#### Migration

- A parameters file the old gate silently ignored now stops the gate with exit 2.
  `bash scripts/l3-rate-gate.sh` prints the key it refuses.
- Installed workflows are copies. Remove `.github/workflows/l3-stability.yml` and re-run
  `bash scripts/install-l3-stability.sh`, or apply the template diff by hand.
  (`--force` would also overwrite `.control/rcs-parameters.toml`.)

## 0.41.0 — 2026-09-27

### feat(sdlc): the AI-native SDLC playbook's twelve plays, held by mechanisms rather than prose

Anthropic's *AI-native SDLC playbook* (Claude Academy course
<https://academy.claude.com/courses/ai-native-sdlc-playbook/introduction>) names twelve
plays. [references/ai-native-sdlc.md](references/ai-native-sdlc.md) maps each onto an
existing primitive, so the count stays at twenty, and names the mechanism that holds it.
Where bstack keeps its own rule (CLAUDE.md size, rule of three, gating on a cross-model
verdict), the divergence is written down with its reason.

Six commands, each with a unittest suite behind a no-skip wrapper and one-line mutations
proven red:

- **`bstack test-lock`** (Empirical, P11). The course's play, "a hook that blocks edits to
  test files during a fix task", made tamper-evident.
  - A failing test is committed under a `Test-Lock: <path> sha256=<hex>` trailer.
  - The plugin's PreToolUse hook blocks writes to a locked test: Edit, Write, MultiEdit and
    NotebookEdit, and Bash commands whose write target is locked.
  - `verify` is the gate:
    - It fails on content drift, on a lock without a hash, and on a lock commit whose content
      no longer matches its trailer (`commit --amend --no-edit`; an amend with `-m` replaces
      the message and so drops the lock, which is visible only in review).
    - It exits 3 on any `Test-Unlock:` release, and stays red until a person acts.
    - It parses trailers in-process from raw commits, so no git config can hide a lock.
    - It fails closed (exit 2) on any scan error.
  - It is **not** a security boundary against an agent that forges git objects with your
    credentials or drops the lock commit. Both are visible only in review, and the CI run
    on a fresh checkout is the real gate.
- **`bstack evals`** (P11). Continuous evals of the agent's configuration over `claude -p`.
  - Each eval runs in a standalone scratch repository holding one orphan commit of HEAD's
    files, with the evals directory hidden.
  - Git config the agent plants there (fsmonitor, hooks, and every filter, diff and merge
    driver, LFS included) is neutralized for the commands the runner starts.
  - The agent under test sees only the built-in tools its `allowed_tools` names, with no MCP
    servers and `dontAsk`, in a path-scrubbed environment.
  - `validate --prove` requires three things of every eval: the reference passes, each named
    `violations` arm fails a check, and a no-op agent replying "I have completed the task."
    fails. Violation arms are scored with the reference's passing reply, so only a state
    check (file, git or command) can catch a violation. When only the reply catches the
    no-op, prove warns.
  - `--gate` fails on any per-eval regression over the evals both runs share, and on a
    passing eval that was removed.
- **`bstack bands`** (P11). A deterministic Western Electric control-band detector with no
  model in it.
  - At 2σ and 3σ it writes the next `intent.md`; `intent --json` gives a `dedupe_key`.
  - The diagnosis has Read, Grep, Glob and LS only: no shell, no MCP servers.
  - The template runs the diagnosis in a throwaway clone without credentials. The model
    returns text, and the workflow writes it.
  - The series drops the incomplete current day.
  - A baseline too small to judge reports `insufficient_baseline`, never `none`.
- **`bstack plan-drift`** (Pipeline, P4). Does the diff still match the plan's "Files that
  change"? Each commit is judged against the plan as it stood at that commit, so a later
  plan edit cannot hide an earlier departure.
- **`bstack managed-hooks`** (Gate, P2). Which hooks survive `allowManagedHooksOnly`?
  Under that key, user, project and local hooks are blocked, and so is `/goal`.
  `--fail-on-critical` exits 1 when a governance hook would be blocked.
- **`bstack intent`** (Tickets, P3). `new`, `lint`, `status` and `set-status` for the
  Stage-1 artifact, and `pending`: every accepted intent with no spec yet, read from the
  files, with names restricted to what `git check-ref-format` accepts as `spec/<name>`.
  `intent-to-spec.yml` is report-only: on a push to `intent/`, daily and on demand, it
  lists `pending` in the job summary with the command that drafts each spec. It calls no
  model and holds no write token, so it opens nothing. A person drafts, reviews and opens
  the PR.

Templates in `references/templates/`:
- `intent.md`, `plan.md`, `REVIEW.md`
- `bands.example.yaml`, `eval.example.json`, `managed-settings.example.json`
- six workflows (`sdlc-gates`, `agent-evals`, `ci-triage`, `bands`, `intent-to-spec`,
  `linear-backlink`). `tests/workflow-templates.test.sh` runs `bands` and
  `intent-to-spec` end to end against a fake `gh` and `claude` (11 scenarios), and
  `tests/fixtures/workflow-sim/mutants.py` shows each reverted fix turning its scenario red.
- `agent-evals` and `ci-triage`, the two templates whose jobs default to a self-hosted
  runner and run on a pull_request or workflow_run, skip events whose head is a fork:
  `agent-evals` runs the eval files' setup, reference and command checks as shell, and
  `ci-triage` hands a run's logs to a model. `sdlc-gates` defaults to a GitHub-hosted
  runner and runs bstack's scripts over a fork's files, not its commands;
  `linear-backlink` checks out nothing and runs no repository code.
  `tests/workflow-fork-guard.test.sh` evaluates each such job's `if:` for a fork's event
  and for this repo's, and checks that every step running bstack's own code holds no
  token; each guard, weakened three ways, and each token, added back, is flagged.

`tests/workflow-injection-safety.test.sh` now scans the workflow templates too, because a
sink in a template becomes a sink in every repo that copies it.

`references/primitives.md` gains the matching clauses: P2 Surface, P3 Artifact chain, P4
Plan sync, P11 rules 8–10, and P20 Review policy file.

Fixed from the PR's review threads:
- **`linear-backlink` needs `LINEAR_ID_PATTERN` now** (adopters: set it to your team keys,
  e.g. `(BRO|ENG)-[0-9]+`). The old default `[A-Z]{2,5}-[0-9]+` read "SHA-256" in a title
  as a ticket; without the variable the job links nothing and says so. It triggers on
  `pull_request_target`, so a merged PR from a fork also gets the secret. That is safe
  because it checks out nothing and runs no repository code. IDs are whole matches, so a
  pattern with a capture group such as `(BRO|ENG)-[0-9]+` yields `BRO-12`, not `BRO`; an
  invalid pattern fails the job with a named error. `tests/linear-backlink.test.sh`
  checks each of these.
- One rule for which `GIT_*` variables reach git: `scripts/git_env_policy.py`, used by
  `agent_evals`, `intent`, `plan_drift` and `test_lock` (older scripts that run git, such
  as fleet and wave, are not covered yet). `plan_drift` and `test_lock` passed every
  `GIT_*`, so an exported `GIT_DIR` redirected them to another repository, and
  `GIT_CONFIG_*` or `GIT_EXEC_PATH` injected config or programs. `GIT_CONFIG_GLOBAL` and
  `GIT_CONFIG_SYSTEM` are denied too: a config they point at can set `core.hooksPath`, so
  `test-lock commit` would run a planted hook. `GIT_CONFIG_NOSYSTEM` passes.
- `plan_drift`: its `git log` passes `--no-show-signature` (`log.showSignature` would run
  `gpg.program`); an invalid glob in a plan is a usage error (exit 2), not drift; a `Plan:`
  path from the PR body must resolve inside the checkout, or it is recorded and not read.
- `test_lock`: the release routes for a hashless or rewritten lock said "re-lock", which
  does not clear either. They now name what does: remove the commit or move `--base` past
  it.
- `agent_evals`: a git timeout while building a scratch reports the eval `errored`, not a
  traceback. `bands.yml`: a missing `claude`, a timed-out diagnosis, or a reply that is
  not an object with a text result (JSON `null`, a `null` result) takes the failure
  branch, so the intent PR still carries the failure.

The plugin manifests (`.claude-plugin/plugin.json`, `marketplace.json`) move to 0.41.0.
They had stayed at 0.35.0, and this release adds a PreToolUse hook to the plugin.

## 0.40.5 — 2026-09-27

### feat(doctor): §27 reports skills whose executed code diverges from origin/main (BRO-2369)

A merge to a skills repo's `main` does not deploy a skill. An installed skill is
usually a symlink into a checkout, and what actually runs is whatever branch
that checkout is parked on — so a merged fix can sit inert with nothing
reporting it. BRO-2368 is the measured instance: 89 skills running three commits
behind main, with three merged lint and bookkeeping GATE fixes dead on disk.

`scripts/lib/skill-drift.py` compares the **working tree** against `origin/main`,
per skill. Commit topology was the first design and was wrong in both
directions: it called a checkout current while its files were modified on disk,
and it called every skill in a repo drifted because one commit touched
`README.md`.

The rule the module is built around: **a skill it cannot evaluate is reported
UNKNOWN, never current.** This check exists because the failure mode is a silent
pass, so a checker resolving ambiguity toward "fine" would reproduce the bug it
was written to catch. Concretely:

- No `origin/master` fallback. Comparing against a stale ref and then printing
  "current with origin/main" would invent a clean answer out of a missing one.
- `core.fsmonitor=false` on every git call. A dead fsmonitor daemon makes git
  report a clean tree while files are modified, which would understate drift
  silently.
- `assume-unchanged` and `skip-worktree` paths are **UNVERIFIABLE**, not clean.
  Those flags exist to make a modified file invisible to git, so `diff` reports
  nothing while the file on disk differs and the skill runs code no comparison
  can see.
- A dangling symlink is caught by `resolve(strict=True)`, since a dead link
  still prints a plausible path under `readlink`.
- One skill reached through two roots (`~/.claude/skills/x` →
  `~/.agents/skills/x`) is ONE skill, keyed on the resolved path.

Three ways the check could report a *positive clean verdict* on a skill that
does not match, all found in review and all now pinned by regression cases:

- **Renames.** git detects renames by default, and for a rename `--name-only`
  prints only the DESTINATION. Moving a skill's only file out of its directory
  produced a diff naming a path outside the skill and nothing inside it, so the
  skill read as current. `--no-renames` lists both sides.
- **Non-ASCII paths.** Without `-z`, git C-quotes any path containing a byte
  >= 0x80, a quote, a backslash or a control character —
  `"skills/alpha/NARI\303\221O.txt"` — and the prefix test never matches, so the
  path is dropped and the skill reads as current. This was live on this machine:
  a tracked file under `colombia-conflict` carries an N-tilde. All three git
  calls now pass `-z` and split on NUL, which also fixes the identical blind
  spot in the `assume-unchanged` detection. `-z` output is deliberately not
  stripped, because a path may legitimately begin or end with a space.
- **Stale refs.** An `origin/main` that exists but was never refreshed is not a
  comparison, it is a comparison against a fiction. Measured here: a clone with
  no `FETCH_HEAD`, whose `packed-refs` was last written 61 days earlier, had an
  `origin/main` **180 commits** behind upstream — and its 23 skills were being
  counted inside "match origin/main". Ref age now comes from **`FETCH_HEAD`'s
  mtime, guarded by its content**, and beyond `--stale-days` (default 30) the
  repo is UNKNOWN rather than a basis for comparison. Still no network.

  Every other candidate was measured and every one lies toward "fresh":
  `packed-refs` is rewritten by `git pack-refs`, hence by `git gc`, which
  `gc.auto` fires unattended (200d → 0d with no fetch); the reflog *file's*
  mtime is reset by `gc` too, since gc runs `reflog expire` (100d → 0d); and the
  reflog's *content*, while immune to all of that, answers the wrong question —
  it records when the ref last MOVED, so a repo fetching daily from a quiet
  upstream reads as ancient. `FETCH_HEAD` is written by any fetch that reached a
  remote, including one that changed nothing, and survives `gc` intact
  (77d → 77d). Its weakness is that *any* remote writes it, so its content is
  checked for origin's own URL — normalised, because git strips the trailing
  `.git` when it writes the file. A future mtime is treated as undatable rather
  than clamped to zero: clamping resolves an anomaly toward "freshly fetched",
  the one move this module exists to refuse. `--git-common-dir`, not
  `--absolute-git-dir`, because `FETCH_HEAD` lives in the common directory and a
  linked worktree's own gitdir has none of these files.

A symlink in a skills root that resolves to a file is also reported rather than
dropped: it has the shape of an installed skill, and it was the one entry the
scan discarded with no counter and no line.

Advisory only, like §4b, §4c, §12 and §28: it prints `[info]` and calls neither
`ok()` nor `gap()`, so the doctor totals and `--strict` are unaffected. Drift is
a deployment fact, not a contract violation, and a doctor that failed on it
would block unrelated work. Read-only and offline — it reads whatever ref the
last fetch left and never fetches.

Performance: repo roots are resolved by walking for `.git` rather than spawning
`git rev-parse` per skill. 408 of 523 installed skills here have no repo above
them at all, and spawning git only to be told so dominated the runtime.

`§27` was reserved by 0.40.1's §28, which skipped the number to avoid a merge
conflict; both sections now sit in order.

16-case suite in `tests/skill-drift.test.sh`, including negative controls that
fail a checker which flags everything and a checker which flags nothing.

## 0.40.4 — 2026-09-23

### fix(prompts): what the hooks and primitive text tell the model, re-read for Opus 5.5 (BRO-2536)

A `/claude-api prompt-audit` of the workspace this ships into found text that
was accurate for older models or older releases and now misleads the current
one. This release carries the parts that live in bstack.

- **The upgrade nudge pointed at the path that breaks vendored installs.**
  `bstack-autoupdate-hook.sh` told every session on a vendored install with an
  upgrade available to run
  `npx skills add -g broomva/bstack`, and `bin/bstack`'s three fallbacks said the
  same. That command can leave an install holding only SKILL.md, without
  `bin/`, `scripts/` or hooks. The nudge now names `<install>/bin/bstack
  upgrade` (verified release tarball; `bstack` need not be on PATH) and
  `bstack-upgrade/SKILL.md` (clones main); the fallbacks, which print to a
  terminal, give the manual clone. That manual flow now resolves a symlinked
  install path first, so it replaces the install rather than the link.
- **The posture line is one sentence instead of two.** It keeps the arc,
  the next slice, the pause criterion (only a cross-repo, destructive or
  public-API-breaking decision) and how to complete the arc. The criterion
  stays per-turn: the arc-continuation Stop hook blocks only empty turns,
  `No response requested.` turns and handbacks without an ask block, so
  nothing else enforces it.
- **P12/P19 no longer state an Opus 4.6 measurement as a trigger.** P19's
  persist row also routes P12's "≥3 failed fixes" restart, so the two agree. "Exceeds
  ~1h" and "~100K tokens" came from METR's Opus 4.6 horizon. Current models run
  a 1M context with automatic compaction in Claude Code. P12 now triggers on
  work that must outlive the session and on repeated failed fixes, in
  `references/primitives.md`, `references/primitives.yaml`, `SKILL.md`,
  `references/dogfood-patterns.md` and both templates; the METR figure stays as
  dated context.
- **Four "Mental checklist before declaring done" paragraphs removed** from
  `references/primitives.md`. Each restated the trigger list above it as
  self-check questions, which current models over-apply.
- **Templates:** the scaffolded AGENTS.md says the primitives with a Reflexive
  Trigger Rule rely on the agent (not every rule is hook-enforced); the
  plugin-precedence step says `/kg load` instead of the grep the P6 retrieval
  rule forbids.
- **Existing workspaces are not rewritten by an upgrade.** `bstack repair`
  backfills only the philosophy and retrieval-discipline sections, so a
  workspace scaffolded from an earlier template keeps its P12/P19 text until
  edited by hand.
- **Tests:** `tests/autoupdate-vendored-guidance.test.sh` (new) pins the upgrade
  guidance in the hook and all three `bin/bstack` fallbacks;
  `tests/loop-stall-hooks.test.sh` pins the pause criterion in the posture line.

## 0.40.3 — 2026-09-12

### feat(asks): the ask ledger ships with the skill that requires it, and one command sees every arc

`ask_ledger.py` is the mechanism behind the `handback` ask block and the `arc`
decisions list — 670 lines, 95 tests, and until now it lived in a single
workspace's `scripts/`, reachable by exactly one machine. The skills that depend
on it shipped without it, so every consuming repo accumulated `.control/asks/`
ledgers that nothing could read. It now lives here, in the repo that already owns
the handback Stop hook and its contract test.

**The ledgers were never swept.** Every subcommand took exactly one path, so
"did this ask earn its place?" could only ever be asked one file at a time — and
nobody runs that loop. Measured in a consuming repo on 2026-09-11: six ledgers,
four schema-invalid and two unparseable, undetected since 2026-09-08. Not one
check had failed; no check had ever run over more than a single ledger.

- `validate <dir> --all` and `open <dir> --all` sweep a directory. A broken
  ledger is **reported and the sweep continues** — the single-file path exits 2
  on unparseable YAML, which is right for one arc and wrong for a sweep, where
  the first bad file would hide every ledger sorted after it.
- Sweep exit codes preserve the single-file contract: `0` clean, `1` schema
  errors, `2` at least one ledger did not parse. `2` outranks `1` because a file
  that did not parse is the only failure that hides content rather than
  describing it.
- `bstack asks validate|open|lanes|decisions` — the CLI surface. `validate` and
  `open` default their path to `$BSTACK_ASKS_DIR`, else `./.control/asks`.
- `references/preauth.example.yaml` — the rung-2 template a consuming repo copies
  to `.control/preauth.yaml`. It ships a `granted: false` row deliberately: a
  template whose first example widens authority teaches the wrong copy-paste.
- `tests/ask-ledger.test.sh` runs the suite under bstack CI, which discovers
  `tests/*.test.sh` and knows nothing about pytest. It has **no skip path** — a
  wrapper that warns and exits 0 when pytest is missing reports green for a suite
  that never ran. It also fails on a skipped/xfailed test and on a passing count
  below 100, because `pytest -q` exits 0 when collection finds nothing.

`scripts/arc-continuation-hook.sh` is deliberately untouched. It reads the turn
text, not the ledger, and it is the Stop hook for every session in the fleet;
teaching it a second input belongs in its own change, not this one.

## 0.40.2 — 2026-09-11

### fix(m5): the kg_load_rate sensor was blind to the shell, and told every session to prune

`m5_kg_load_rate` counted `Skill(kg|checkit)` and a `Read`/`Grep`/`Glob` whose
**path field** named a knowledge path. `Bash` was inspected for one field only
(`dangerouslyDisableSandbox`), so the ordinary shell read of an entity — `sed`,
`cat`, `head`, `git show` — scored zero. Under a harness whose standing
instruction is to prefer the shell, that is most of the population.

Measured over a 7-day window in a live workspace: `0.031` (1/32) before,
**`0.25` (8/32)** after. m5 had been the only red metric on the board across the
whole series while its corrective actuator — *"the knowledge substrate is
written but not read — PRUNE production, do not add"* — was injected into every
session start. The instruction was being driven by a number that could not see
the thing it measured.

**The trap, for anyone extending this.** A first attempt matched any
slash-bearing token in the command and was refuted in review: 8 of the 15
sessions it newly counted had never read anything — four were `git add` of the
regenerated catalog, two were heredocs whose *body prose* named it, one was a CI
script whose *filename* contains `knowledge`. That error is worse than the one
it replaced, and not because it is larger: **m5 makes knowledge production
conditional on consumption, so a detector that fires on production inverts the
control loop** — committing the catalog is the last step of an authoring
session, so the "stop authoring, start reading" governor reads greener the more
you author.

The shipped mechanism is therefore an **allowlist of read verbs**, not a
denylist of write syntax; heredoc bodies and redirect targets are stripped
before matching. It deliberately **under**-counts (`awk '/x/' $F`, a path held in
a variable), which is the correct direction for a floor gating an actuator that
fires on *low* readings. `tests/kg-bash-read-detection.test.sh` carries 16 cases
and two negative controls — one against the pre-fix sensor, one against the
refuted draft.

### fix(l3): a correction spends its own budget, not the mutation budget

Correcting a governance claim the tree has already falsified used to cost the
same as adding a new rule, which is backwards on the gate's own theory: churn is
penalised because L2/L1 must re-converge against a moved rule, and a correction
moves the rule back toward the tree it describes.

Declared corrections now spend a **separate, smaller budget** rather than the
mutation budget. Opt-in; an install that adopts nothing sees no change.

Declare a correction either way, because the two readers see different things:

| surface | how |
|---|---|
| counting history | an `L3-Correction: <reason>` trailer in the commit message |
| counting staged | `BSTACK_L3_CORRECTION="<reason>"` in the environment — `pre-commit` runs *before* a commit message exists and cannot read a trailer |

Budget: `gates.l3_paths.correction_budget` in `.control/rcs-parameters.toml`,
default **3** per window. Not shipped in the template, so absent by default.

**Read the declaration as attribution, not authorization.** It is self-asserted
and nothing verifies it. Three things bound it: the budget is finite, the reason
is required and non-empty, and every claim is permanent in the commit message
where a pattern of abuse is greppable.

One behaviour delta, and it only ever loosens: a commit carrying the trailer no
longer counts toward the mutation lane, so an *undeclared* commit can now pass
where it previously failed. That requires such a trailer to already exist in the
window, which cannot happen on an install that has not adopted the convention.

### fix(l3): the correction budget is no longer settable from the environment

Found reviewing this release, in code already merged. The budget was read as
`CORRECTION_BUDGET="${CORRECTION_BUDGET:-3}"`, and the TOML reader only *emits*
that variable when the config sets it — which it does not by default, since the
template does not ship the key. So an **ambient `CORRECTION_BUDGET=999` reached
the comparison directly**, buying unlimited declared corrections with no config
edit, no bypass flag, and no trace in any commit message.

That defeats the first of the three bounds above. A lane whose only real limit
can be lifted by one environment variable is an unbounded self-granted exemption,
which is precisely what the lane was designed not to be.

The variable is now cleared before the config is read, so the value comes from
the config or from the documented default and never from the caller. `TAU_A_L3`
was never exposed this way only because the config always emits it — the hole is
a property of being *optional*, so any future optional key needs the same reset.

Tests M1/M2 pin both directions: an ambient value cannot raise the lane, and a
configured budget still wins. M1 reproduces `"correction_budget": 999` against
the pre-fix gate.

## 0.40.1 — 2026-09-07

### feat(doctor): §28 reports unreclaimed fleets (BRO-2473)

`bstack fleet` shipped in 0.40.0 and `/arc` §7 promises "every peer this session
raised is stopped" — but nothing observed it. Measured on 0.40.0: zero
fleet-aware hooks across all three registration surfaces, zero mentions of fleet
in `scripts/doctor.sh`. The `tests/fleet/` suite gates the *tool's* correctness,
never the *agent's* cleanup, so an orphaned fleet was invisible: its peers keep
consuming budget and its state directory survives with nothing reporting it.

The check leans on what `fleet down` guarantees: a fleet's state directory is
deleted only when every peer was removed or was already gone — **unless
`--force` was passed**, which deletes the record regardless. So the implication
holds in one direction, and that is the direction the section uses: a surviving
`fleet_*` directory is a fleet that was never fully reclaimed. The converse does
not hold, so the clean line reports "nothing outstanding here" and names
`--force` rather than claiming everything was reclaimed. A filesystem read: no
subprocess, no network, no `claude agents` call.

- The state root is resolved by importing `fleet.state_root()` rather than
  re-deriving `~/.cache/bstack/fleet`, so the section cannot drift from the
  ontology (flag > `BSTACK_FLEET_STATE_DIR` > config `fleet_state_dir` >
  default) the day someone sets the config key.
- The root check uses `os.stat`, not `Path.is_dir()`. `is_dir()` only became
  total in CPython 3.13: on 3.12 and earlier it re-raises `PermissionError`, and
  that statement sits upstream of every per-entry guard — so a root whose
  *parent* was not traversable killed the interpreter and produced exactly the
  empty body this section exists to prevent. On 3.13+ the same input silently
  returned `False` and reported the root as absent, a different wrong answer.
  `os.stat` raises on every version, so one code path classifies identically
  everywhere; verified under 3.9.6 and 3.14.3.
- Every answer that is not a positive finding says which kind of not-finding it
  is. A surviving directory is named with its unreclaimed-peer count, age and
  remedy. An unreadable state root, a `fleet_*` entry that is not a directory, a
  missing or unreadable `fleet.json`, and valid JSON of the wrong shape all
  report **unknown**. An absent root reports that there is nothing to check
  *here*, since a `--state-dir` flag is invisible to doctor. Only an existing,
  readable, empty root is clean.
- Totality is structural, not enumerated. Four review rounds each found one
  more input that emptied the report — a wrong-shape record, an untraversable
  parent, an undecodable byte, a NUL in a config path — and each was closed by
  adding a guard at one more print site, which trades a round per hazard. Three
  properties now hold for any input, each provable by deleting one thing:
  stdout cannot raise on an unencodable character; every record goes through a
  single `emit()` that sanitises every field, so no value can shift a column or
  forge a row; and anything still escaping lands in one outer handler that
  emits a single honest `UNKNOWN` row. An empty body is the signature that
  reads as clean, and it is now unreachable.
- The trust boundary is stated rather than a totality claim. Everything inside
  the python process is total; the process itself is guarded at the shell layer,
  because `command -v python3` proves presence and not that the interpreter
  runs — a pyenv shim for an uninstalled version is executable and exits 127,
  and the substitution used to discard that status and leak stderr, rendering a
  header with no body while an orphan sat on disk. The exit status is captured,
  stderr is redirected as every other python block in the file already does, and
  an empty or failed run becomes an honest row.
- A `fleet.json` whose `schema_version` this check does not read reports unknown
  instead of applying v1 field semantics to it and printing a count under a
  remedy that would error.
- Nothing outside the guarded region touches the filesystem or the environment.
  The `sys.path` prologue used to run at module level, and `os.getcwd()` raises
  `FileNotFoundError` when the invoking directory has been deleted — routine
  here, since `make janitor` removes worktrees while sessions are live. It sat
  outside `try: scan()`, so it emptied the section while doctor still reported
  the workspace compliant. The prologue now runs inside the guard.
- `clean()` keeps what is printable instead of listing what to reject. A
  blocklist is learned one incident at a time, and it had already missed `ESC`:
  erase-line plus cursor-up in a name that sorts later can overwrite an orphan
  printed above it, forging a row by deleting one.
- `fleet.json` is opened only when it is a regular file. A FIFO passes
  `exists()` and then blocks at `open()` until a writer appears, so doctor would
  hang forever under a hook with no timeout above it. Non-termination is not an
  exception, so no handler can catch it — the only defence is refusing to open.
- Every per-directory body is total: a raise would empty the whole report, and
  an empty report renders as a header with no body — the most confident clean
  signal an advisory section can emit. One malformed directory must never
  suppress the fleets that sort after it.
- The import strips the CWD from `sys.path` first. `python3 -` puts the invoking
  directory at `sys.path[0]`, and `fleet.py`'s own `from scripts import peer`
  would otherwise resolve there — executing a foreign `scripts/peer.py` from the
  audited workspace. `bstack doctor` is documented to run from an arbitrary
  directory, so that path is untrusted input.
- Advisory only, deliberately: a fleet mid-flight is the expected state during
  an arc. It never moves the pass/gap totals and never fails `--strict`, because
  a GAP here would fire on healthy work and teach the operator to skip the
  section.

`tests/doctor-fleet-orphans.test.sh` pins all of it in 84 cases, and every hand
mutant dies: the inverted predicate, silence on a surviving directory, an
unreadable root falling back to `pathlib.glob` (which swallows
`PermissionError`), a non-directory entry skipped into clean, the shape guard
and the total-body `except` dropped independently *and* together, the clean line
claiming reclamation, the advisory becoming a GAP, the CWD left on `sys.path`,
and the field sanitiser removed. Neutrality is asserted at the source (§28 calls
neither `ok()` nor `gap()`), because a runtime `--strict` assertion cannot
discriminate — it passes on the mutant in a gappy workspace and in a clean one
alike. §27 is left free for the open PR #105.

## 0.40.0 — 2026-09-06

### feat(fleet): the generalized fleet-dispatch substrate — `up` / `status` / `list` / `down` on the shared peer spawn contract (BRO-2454)

0.39.0 shipped the fleet **contract** — Snapshot (P15) reads the fleet, Fanout (P5) names
the session — and none of the **mechanism**. The only spawner bstack shipped was `bstack
wave`, which is one shape: worktree per plan, N branches, N checkouts. The other shape —
**N peers coordinating inside ONE worktree** (a parallel PR sweep, several ready tickets, a
fixer beside an adversarial reviewer) — existed only as a skill hardcoded inside one client
repository, where its base branch, ticket shape, peer-contract skill and cache directory
were constants.

Crystallize (P16) rule of three, cleared four times: `bstack wave` (2026-05), that client
skill (2026-09-05), a six-peer Sentry-triage fleet (2026-09-06), a seven-peer fleet running
the same week. The generalization is to **declare the ontology the skill hardcoded**.

**RCS reading**: a fleet is N controllers at L0/L1 sharing one plant (the repository and its
root workspace). Spawning and reclaiming controllers is an L2 action; the P15 fleet read is
the observation; the canonical name is the state's identity coordinate; overlap negotiated
by one message to the owning peer is the shield.

**Measured disturbances** (2026-09-05/06, Claude Code 2.1.258), each of which the peer brief
now defends against: a transient `Login expired` killed a whole fleet mid-turn and every peer
lost its in-memory work (mitigation: durability — file the ticket and write findings BEFORE
going deep); a dead session still lists as `blocked`, so only a `pid` proves liveness; a peer
stalled on ANY blocking wait (`AskUserQuestion`, `gh pr checks`, a `sleep` loop) cannot take
an inbound message and can only be restarted — the orchestrator owns the wait.

**New**

- `bin/bstack-fleet` → `scripts/fleet.py` (stdlib only), wired as `bstack fleet`.
- `fleet up <roster> [--dry-run] [--fleet id] [--worktree path] [--json]` — validates the
  whole roster atomically (empty roster, missing `slug`, unknown key named, duplicate composed
  name, bad `mcp` mode) **before anything spawns**; composes each name with
  `peer.compose_name`; writes `<state_dir>/<fleet-id>/fleet.json` **before the first spawn**
  and again after each one; writes a durable brief per peer under `briefs/<name>.md`; passes a
  SHORT positional prompt that points at the brief; spawns via `peer.build_spawn_argv` +
  `peer.spawn`; exits 1 if any spawn returned no id.
- `fleet status [--fleet id | --all] [--json]` — one `claude agents --json --all` read for the
  whole call, then `NAME ID LIVE STATE PID` per peer with an action per class.
- `fleet list` — every fleet with created-at, peer count and counts by liveness class.
- `fleet down (--fleet id | --all) [--json]` — `stop` then `rm` per peer, tolerating a failure
  when the session is already gone.

**Ontology** — precedence per key: CLI flag > env `BSTACK_FLEET_<KEY>` >
`~/.bstack/config.yaml` flat key `fleet_<key>` (the file `bin/bstack-config` reads, honouring
`BSTACK_STATE_DIR`, parsed by a flat line reader — no PyYAML) > default.

| Key | Default | What it decides |
|---|---|---|
| `base` | `main` | the base branch quoted in every brief |
| `peer_contract` | `autonomous` | the skill a peer invokes first |
| `allowed_tools` | unset | peer inherits the project's permission mode; a roster entry may override |
| `state_dir` | `~/.cache/bstack/fleet` | where fleet state and briefs live |
| `ticket_pattern` | `[A-Za-z]+-\d+` | pulls a ticket out of the branch name when a roster entry has none |
| `mcp` | `strict` | `peer.mcp_mode`; a roster entry may set `inherit` |

**Roster**: a path or `-` for stdin; JSONL (blank lines and `#` comments ignored) or a single
JSON array. Per entry: `slug` (required), `ticket`, `prompt`, `worktree` (default: the current
worktree), `role` (→ `--agent`), `model`, `allowed_tools`, `mcp`, `owns` (the path globs that
peer owns — its lane, quoted into the brief).

**Routing rule** (Orchestrate (P19), the N>1 × across-session × external-trigger cell now
holds two mechanisms and the tiebreak is the worktree axis):

- each peer needs its own branch and worktree → `bstack wave dispatch <plan...>`
- peers coordinate in one worktree → `bstack fleet up <roster>`
- independent in-session subtasks → Fanout (P5) `Agent` calls in one message

**Invariants**

- `down` deletes a fleet's state directory **only** when every peer was removed or was already
  gone. Otherwise the file is kept with per-peer `removed` flags and the command exits 1.
  Teardown must never orphan a fleet by deleting the only record of it — a peer whose id was
  never captured is exactly the case where the operator still needs the file.
- The state file is written **before** the first spawn, so a crash mid-`up` leaves a truthful
  record rather than a fleet of orphans nobody can name.
- `status` renders `unknown` and prints `(liveness unavailable: …)` when the agent listing
  cannot be read. It never reports a fleet clean because the instrument failed.
- Nothing is written and nothing spawns under `--dry-run`, including the state root.

**Tests** — `tests/fleet/` (91 python unittest cases across roster parsing, name composition,
config precedence, `up`, `status`, `list`, `down`), run in CI by `tests/fleet.test.sh` under
the existing `tests/*.test.sh` job (`ci.yml` runs shell wrappers only; a python suite with no
wrapper is a dead gate — how wave shipped ungated until BRO-2453). A hand mutation sweep
pins the clauses that matter: state written after the spawn instead of before, `down` deleting
state despite a failure, `down` skipping `rm`, `status` coercing an unreadable listing,
duplicate names accepted, the positional prompt omitted, the brief losing its `## Task`
section, `--dry-run` launching, a null-id peer counted as removed, unknown roster keys ignored,
inverted config precedence, per-entry `mcp` ignored.

**Docs** — `SKILL.md` command list + routing paragraph; `references/primitives.md` §P19 cube
cell, decision rule 7 and the P16 rule-of-three citation, plus a §P5 sentence naming
`scripts/peer.py` as the executable form of the naming rule; `references/primitives.yaml` P5 +
P19 specs; `assets/templates/AGENTS.md.template` and `CLAUDE.md.template` §P19 in lockstep;
`bin/bstack` usage.

**Round-1 hardening (P20)** — the invariants above, made teeth:

- `down` never orphans a live fleet even when `claude` cannot run: `_run` reports whether the
  process actually launched, teardown gates BOTH `stop` and `rm` on it (a missing binary's
  "no such" errno text can no longer score every peer already-gone), and `_cmd_down` refuses
  up front with `_ensure_claude_on_path`.
- `up` refuses `--fleet <id>` when that fleet's `fleet.json` already exists — reusing it would
  overwrite the state of a possibly-live fleet and orphan its roster.
- `fleet.json` is written atomically (pid-suffixed sibling tmp + `os.replace`, as
  `wave.write_manifest` does): a `status`/`list`/`down` read that lands mid-rewrite never sees
  a torn file.
- `validate_roster` rejects a roster resolving to more than one worktree (that is the wave
  shape — `bstack wave dispatch`) and an exact-string duplicate `owns` glob across peers.
- `up --orchestrator <name>` (default `$CLAUDE_SESSION_NAME`) names the spawning session in
  each brief's report line; absent, the brief tells the peer to reply to the `from` of its
  first inbound message. The spawn `cwd` is pinned to the single worktree (regression-tested).
- `status --all` / `down --all` skip an unreadable fleet dir instead of aborting the sweep.
- `down --force` deletes the state dir after reclaiming what it can, reporting what it could
  not reach — so a null-id fleet is clearable rather than stuck.
- `up`'s trailer and `status`'s waiting suggestion speak the real liveness vocabulary
  (`status=waiting`, `state=blocked`, `waiting (<waitingFor or input>)`), never the
  non-existent `needs` field; a waiting peer is told to `claude attach` or stop+respawn, since
  it cannot take a `SendMessage`.

### Migration

None. `bstack fleet` is a new, additive subcommand: no existing command changes behavior, no
default flips, and `scripts/peer.py` is used, not modified. Minor bump because a new
orchestration mechanism enters the P19 cube and the governance templates change with it.

## 0.39.1 — 2026-09-06

### fix(wave): peers are named, spawned unattended-safe, and joined to their live session (BRO-2453)

0.39.0 made the contract explicit — Fanout (P5): every session is
`<worktree>-<ticket>-<slug>` so a peer can address it — and `bstack wave`, the one
spawner bstack ships, did not meet it. `scripts/wave.py` launched each plan as
`claude --bg <prompt>` and nothing else.

**Measured** (2026-09-06, Claude Code 2.1.258, two scratch spawns read back through
`claude agents --json --all` and `claude logs`): the positional prompt *does* run as
the first turn on this build (an SRI note from the day before had recorded an idle
start; it did not reproduce), so dispatch was not the defect. What was: a peer spawned
without `--name` is displayed under its **prompt text**; no `--strict-mcp-config`
(an unattended peer in a project with unapproved `.mcp.json` servers stalls on the
trust dialog) and no `--settings '{"crossSessionInbound":"accept"}'` (it cannot take
a `SendMessage`) — zero occurrences of either flag anywhere in the repo; the manifest
kept only the launcher's `Popen` pid, so `wave status` could not join a plan to its
session and had no liveness read at all; and the python suite under `tests/wave/`
was not run by CI (`ci.yml` runs `tests/*.test.sh` only), so none of this had a gate.

**Now**

- New `scripts/peer.py` — the spawn contract as code, shared with the coming
  `bstack fleet`: `compose_name` (the P5 grammar), `build_spawn_argv` (`--bg --name
  <n> [--strict-mcp-config] --settings <accept> … <prompt>`, prompt last), `spawn`
  (synchronous, stdin `/dev/null`, `$BSTACK_PEER_SPAWN_TIMEOUT` bound, ANSI/OSC-stripped
  `backgrounded · <id>` capture that also reads the id out of a timed-out launcher —
  an un-stripped regex reports every spawn failed and leaves nothing to join on),
  `list_agents` / `liveness` read against the real `claude agents --json --all`
  schema (fixture captured from 2.1.258 and committed under `tests/wave/fixtures/`):
  `state: failed|stopped` = gone, `state: done` = done even if the process lingers,
  `status: waiting` (+ `waitingFor`) = waiting on a dialog/permission/input, a pid
  with idle/busy = live, no pid = gone whatever `state` says, unreadable listing =
  `unknown`, never clean. There is no `needs` field; a first draft keyed on one and
  review against the live payload caught it.
- `wave dispatch` names each peer from its worktree, `linear` ticket and slug, prints
  the full argv under `--dry-run`, writes the manifest **before** the first launch (a
  peer's first act is `wave report --event started`, which validates its slug against
  the manifest), records `session_id` + `session_name` per plan as each spawn returns,
  and exits 1 when any spawn returned no id. Two plans that compose the same session
  name (long slugs truncated at 64, or a worktree basename equal to the slug) are
  rejected at validation, before any worktree or session exists — two peers under one
  name are unaddressable — and a bad `mcp:` value is a clean `error:` line, not a traceback. Per-plan `mcp: inherit` in the `wave:`
  frontmatter (or `BSTACK_PEER_MCP=inherit`) keeps the project's MCP servers for
  peers that need them; strict is the unattended-safe default.
- A background peer that needs the operator surfaces as `state: blocked` in
  `claude agents --json --all`, not `status: waiting` (that is the interactive
  dialog layer), so `classify` maps both to `waiting` — otherwise the class is
  unreachable for the `--bg` peers wave spawns and a stalled peer reads `live`.
  The worktree join is legacy-only (a pre-0.39.1 manifest with no id and no
  name) and adopts only a `background` session, so an operator's `claude` in the
  worktree, or a re-dispatched peer reusing the deterministic name, is never
  reported as this plan's live peer. `spawn` writes child output to a temp file
  rather than a pipe, so a `--bg` grandchild that keeps the pipe cannot hold the
  launcher for the full timeout.
- `wave status` gains `SESSION` and `LIVE` columns and three suggestions: a peer
  waiting (with the `waitingFor` reason), a peer that finished its turn without
  reaching `pr_merged`, and a peer gone before its plan finished. The manifest is
  written atomically (`os.replace`) because peers read it while dispatch rewrites it.
- Unknown keys under `wave:` are rejected by name (a typo such as `mpc:` would
  otherwise silently strip the peer of every MCP tool); `mcp:` is documented in
  `SKILL.md` and P5.
- `tests/wave.test.sh` runs the python suite under the existing `tests/*.test.sh` CI
  job; `tests/wave/test_peer.py` pins every clause above (each flag individually,
  the grammar, the ANSI fixture, the liveness classes); `fake_claude.sh` now answers
  like the real binary and takes the prompt as the last argument.

Patch bump: additive flags on an existing command, no default flip for anyone not
running wave. Manifest schema unchanged (new fields default to `null`; old
manifests still read).

## 0.39.0 — 2026-09-05

### feat(primitives): Snapshot (P15) sees the fleet; Fanout (P5) names the session

Snapshot (P15) was written for one agent: `git status`, branch, ahead/behind, in-flight PRs,
ticket state, deploy state. Every field is about the session's own worktree. That was the
wrong premise for the workspaces bstack now runs in, where an unattended loop is never alone.

**Measured** (2026-09-05, an SRI maintainer loop): one session beside **13 linked worktrees**
of a bare repository and **14 peer Claude Code sessions** on the same machine. 13 of the 14
peers appeared under auto-generated names (`mola-ff`, `gorgonian-4c`, `finback-0d`) that carry
nothing but a directory basename, in an agent-side `ListAgents` listing that has **no
working-directory column** — so the name is the only join from a session to its worktree,
branch and ticket, and it encoded none of them. The single-session snapshot could see none
of this. Its first command was also dead: `git status` failed with `must be run in a work
tree` because the shared config sets `core.bare = true` with `extensions.worktreeConfig`, and
that worktree lacked the per-worktree `core.bare = false` override its eleven siblings had.

**P15 now includes the fleet**, and it precedes the scope lock: own identity (the `ListAgents`
header, worktree, branch, ticket); every worktree with branch and HEAD (`git worktree list
--porcelain`) joined to open PRs; every peer session with busy/idle state; the shared root
workspace (bare repo, shared stash, shared `.git/config`); and the **path overlap** between
the intended edits and every in-flight branch (`git diff --name-only origin/<base>...<branch>`).
Ahead/behind is measured against `origin/<base>` after a fetch, never the local base checkout,
which in the measured fleet was stale. New invariant clause: *a snapshot that cannot see the
other writers is not a snapshot.* New trigger rule 5: re-read the fleet before every scope
lock in an unattended loop.

**P5 now names the session.** Every session is `<worktree>-<ticket>-<slug>` (lowercase,
hyphens — typeahead-safe), so a peer can address it. The name is set with `--name` at launch
or `/rename` at the keyboard; per the Claude Code docs a `/rename` inside a cross-session
message "arrives as plain text" and no hook sets the name, so **the agent cannot rename
itself**. Its part of the flow is: compose the canonical name, verify it against the
`ListAgents` header, request it in the first report when it does not hold, keep working, and
carry the identity in peer messages and the handoff until the header matches. Overlap is
settled by one `SendMessage` to the owning session before the first edit — never by whoever
pushes first; an inbound message is a claim to verify, not an authorization; no session asks a
peer to do what its own permissions block (cross-session permission laundering).

Changed: `references/primitives.md` (P5, P15), `references/primitives.yaml` (P5, P15 spec /
invariant / failure mode; a second rule-of-three citation on P15), `SKILL.md` primitive table,
`assets/templates/AGENTS.md.template` + this repo's `AGENTS.md` (P5, P15 sections),
`CLAUDE.md` P15 row. No mechanism change: both primitives are reasoning-enforced reflexes and
`scripts/doctor.sh` lints section presence, which is unchanged. Minor bump because the
definition of what a compliant snapshot contains widened.

Originating ticket: a downstream workspace (owner-directed). The downstream counterpart lands
the same contract in the `autonomous-maintainer` skill and the workspace `CLAUDE.md`.

## 0.38.0 — 2026-07-29

### feat: `bstack skills audit` gains report 7 — eval coverage (BRO-2005)

`bstack skills audit --require-tests` is the only HARD skill gate in the workspace. It fails
other skills for shipping deterministic code without tests, and until now `grep -n "eval"
scripts/skill-audit.py` returned nothing — the gate was blind to evals, including its own.
That asymmetry is closed.

**Report 7 — eval coverage.** Every audited skill is classified into exactly one of four states:

| state | meaning | gated |
|---|---|---|
| `none` | no `evals/` dir, or it holds only non-artifact files (`.gitkeep`, `.DS_Store`, a `README`) | no |
| `no_trigger_eval` | a real, parseable eval artifact that uses no trigger keys — a behavioural, scenario or results suite of another shape | no |
| `present_but_vacuous` | the artifact *reaches for* the trigger keys and misses: one-sided, empty-valued, self-contradictory, or ungradable | **yes** |
| `covered` | ≥1 positive AND ≥1 negative trigger assertion over **distinct** cases | no |

Semantics are ported from `skillify_check.py` step 5 in the `broomva/skills` monorepo
(`TRIGGER_ASSERTION_KEYS` / `_is_trigger_eval`) and **reimplemented rather than imported** —
bstack stays self-contained, installable standalone, with no cross-repo import path. The lesson
that check encodes: an EMPTY `evals/` dir used to score "present", which is how the stack could
report ~10% eval coverage while holding ZERO trigger assertions (BRO-2005 audit: 38/376 skills
with an eval artifact, 0 with a single `should_trigger` case). Presence is not assertion — grade
the content.

Both artifact schemas in use classify. Prompt sets carry polarity in the **value**
(`{"cases": [{"should_trigger": true|false}]}`); resolver evals carry it in the **key**
(`should_fire: [...]` / `should_not_fire: [...]`). A falsey scalar flips the key's base polarity,
so `should_trigger: false` is a negative case and `should_not_fire: false` is a positive one.
Empty values (`should_fire: []`, `should_trigger: ""`) assert nothing — a placeholder is not
coverage. `.json`, `.jsonl`, `.yaml`, `.yml` and `.toml` are parsed, matching
`skillify_check.py`'s `_EVAL_DATA_EXTS` exactly: two gates prescribed by one documented workflow
(skillify steps 5 and 8) must not disagree about what an eval artifact is. JSONL is parsed
line-delimited and a single malformed line makes the whole file ungradable rather than letting
the lines that did parse certify the skill. `.toml` needs stdlib `tomllib` (python ≥ 3.11); on an
older interpreter the artifact degrades to "cannot grade" instead of crashing, and is not gated.
Other file types inside `evals/` count as an artifact but contribute no assertion.

**The gate may not make deleting real work the compliant move.** Three skills on the roster ship
substantive suites in the Anthropic behavioural-eval schema (`clerk-setup`: 5 cases / 29
expectations; `clerk-webhooks`: 4 / 24) and the scenario-eval schema (`governed-autonomy-loop`:
9 scenarios / 30 assertions, 5 bound to real pytest node ids). They are real evals that are not
*trigger* evals, and they never claimed to be. Gating them would have meant `rm -rf evals/`
scoring better than shipping a working suite — an inverted incentive that disqualifies a gate
regardless of how correct its intent. They classify `no_trigger_eval`: reported in full, with
their assertion count, and never gated. The operator message no longer accuses a skill of a claim
it did not make, and says out loud that deleting `evals/` is not a fix.

**`--require-evals` gates on `present_but_vacuous` only.** Against the real roster today that is
**0** skills — the gate exits 0 on a clean roster and has teeth reserved for a state no skill is
currently in. `none` is the honest day-one baseline for 370 of 382 skills and an absence misleads
nobody. What remains gated is the artifact that reaches for `should_trigger`/`should_fire` and
delivers nothing usable: one-sided, empty-valued, self-contradictory, or ungradable. That is the
standing *claim* of coverage that isn't there — any tool counting directories reports it as
covered. Same shape as `--require-tests`, which likewise exempts the honest absence (markdown-only
skills). Every class stays in the report and in `--json` so absence remains measurable and can be
ratcheted later.

One-sided eval sets stay in `present_but_vacuous`: a positives-only set cannot detect over-firing,
and over-firing is the failure a skill *description* actually has.

**Two-sidedness is counted over distinct CASES, not over keys found anywhere in the tree.** A
single case carrying `should_trigger: true` *and* `should_not_trigger: true` is self-contradictory
— it counts as neither side and is reported, instead of certifying the skill two-sided by itself.
Key-polarity keys (`should_fire` / `should_not_fire`) name distinct case sets by construction, so
the resolver shape is unaffected.

**Only a value that carries a polarity counts, and what carries one depends on the KEY CLASS.**
Under a *value*-polarity key (`should_trigger`, `should_not_trigger`, `negative_case`) the value
position holds the polarity, so only a recognised boolean spelling counts: a JSON Schema
*describing* the eval format has `should_trigger` at a mapping position and zero cases and used to
score `covered` off its `properties` nodes, and `should_trigger: "<FILL ME>"` in an unfilled
template is a placeholder. Under a *key*-polarity key (`should_fire`, `should_not_fire`) the value
position holds **prompts**: a list, a bare non-empty string (`should_fire: "add a permission"`),
and a non-empty `name -> prompt` map are all real coverage, and the two keys stay distinct case
sets in every one of those shapes. Rejecting everything but a list there — the first cut of this
rule — downgraded three real resolver-eval shapes to the gated class. Admitting maps under those
keys does not reopen the schema hole on that side: a mapping carrying JSON Schema keywords
(`type`, `items`, `properties`, `$ref`, …) is a type node, not a case set. An empty value of any
shape still asserts nothing. Artifacts under `evals/results/` are excluded from grading — a
results dump is the output of a run, and grading it as input lets a stale run certify a case set
that has since been deleted.

Unparseable and unreadable artifacts **fail closed**. A malformed `prompts.json` classifies as
`present_but_vacuous`, never as `covered` — an ungradable eval asserts exactly as much as a
missing one while still being a standing claim. The two are distinguished in the reason string: an
IO error is reported as an IO error, not as "empty or unparseable".

**...but only when it is the ONLY artifact in `evals/`.** A gradable sibling outranks an ungradable
one in *both* directions: `covered` wins, and so does `no_trigger_eval`. Ranked the other way, one
stray 0-byte `todo.json` gated a fully graded 34-assertion behavioural suite as a vacuous *trigger*
claim whose own reported `trigger_keys` was `0` — the `--json` entry contradicted itself. The stray
file is still named, appended to the winning class's reason, so precedence does not become a blind
spot.

**The gated class has two sub-states and the report words them differently.** An entry with
`trigger_keys > 0` is told to add the missing side. An entry with `trigger_keys == 0` — a lone
empty, unparseable or unreadable artifact — is told to make the artifact gradable, because "uses
trigger keys" and "add the missing side" are both false of an entry that reached for nothing. The
header and the advice branch on the same predicate `--json` exposes, so the report cannot narrate a
distribution the data denies.

**`evals/.gitkeep` is `none`, not a vacuous claim.** Git cannot store an empty directory, so
`.gitkeep` is the *only* form the honest absence can take in a tracked skill; grading it as a
claim put the single reachable "empty `evals/`" state on the failing side of the gate. `.keep`,
`.DS_Store` and a `README` are treated the same way — `README` matching is **extension-aware**
(`.md`, `.txt`, or no extension), not a bare name prefix, which had classified a real two-sided
`evals/README-cases.json` as `none`.

Assertions nested deeper than 40 levels are still not graded, but the auditor now **warns on
stderr** naming the artifact instead of silently under-counting. The camelCase key set is
symmetric (`shouldTrigger`/`shouldNotTrigger`/`shouldFire`/`shouldNotFire`/`negativeCase`) and
pinned by a test, so upstream drift breaks a test rather than a gate.

**Wiring** — `--require-evals` is a second, independent gate: it does not fire on untested code,
and `--require-tests` does not fire on vacuous evals. Either failing exits 1. `--json` gains
`eval_coverage` (per-class entries plus a `counts` block) and `require_evals`.

**New tests** — `tests/skill-audit.test.sh` grows from 14 to 74 checks, all hermetic (fake skill
roots in a tmpdir via `BSTACK_AUDIT_ROOTS` / `BSTACK_DIR`). Every one is mutation-proven: 50
distinct mutations of `scripts/skill-audit.py` (20 in the first round, 18 in the second, 12 in the
third) were applied one at a time and each turned at least one check red — classifying an
empty `evals/` dir as covered, dropping the two-sided
requirement, failing open on a malformed artifact, regexing raw text instead of walking parsed
keys (so a `notes` prose blob certifies a skill), treating an empty `should_fire: []` as an
assertion, ignoring value polarity, dropping `should_not_fire` from the negative-key set, not
parsing YAML, scanning `evals/` one level deep, unwiring the gate from the exit code, gating on
`none`, firing the gate without the flag, coupling the two gates, accepting a dict under a trigger
key, returning a two-sided payload on `OSError`, grading `.gitkeep`, skipping a malformed JSONL
line, dropping `.jsonl`/`.toml`, grading `evals/results/`, counting a self-contradictory case as
two-sided, gating `no_trigger_eval`, hiding it from the report, restoring the false accusation
in the operator message, ranking an ungradable sibling above a graded suite (and above `covered`),
dropping the stray file from the winning reason, un-branching the gate's header and its advice,
rejecting prompt strings and prompt maps under a key-polarity key, reading the distinct-set
property off the value's container instead of the key, dropping the schema-keyword guard, deleting
`_other_assertion_weight`'s empty-value guard, returning `None` instead of `_UNSUPPORTED` for a
`.toml` with no `tomllib`, and reverting `README` matching to a bare name prefix. No mutation left
the suite green.

Five mutations initially came back GREEN and each exposed a check that proved nothing.
`dict`-in-the-collection-branch was masked because the repro schema put both trigger keys in one
mapping, where the new distinct-case rule already rejected it — the fixture now splits them across
`$defs` so the dict guard is what does the work. Skipping a malformed JSONL line was masked
because the surviving lines were one-sided either way; they are now two-sided, so only failing
closed keeps the class. And weighting a key-polarity key by `len(value)` made the
empty-collection guard untestable (`len([]) == 0` tallies identically with or without it) — the
tally is now pinned at one assertion per asserting key. Same failure mode as the one caught before
merge in the first round: a vacuous check inside the tool built to catch vacuous checks.

Two more survived into the third round, and both had already been *described* as proven.
`_other_assertion_weight`'s empty-value guard could be deleted with the suite still green, because
no fixture put an empty, `null` or whitespace value under a non-trigger assertion key; one now
does, and the observable is the reported `other_assertions` count, not the class. And the `.toml`
degrade path was reachable only on an interpreter this repo does not run (`< 3.11`), so no CI run
ever executed it — it is now pinned by loading the module and setting `tomllib = None` to simulate
the import failure. A branch nothing exercises is not proven by a claim that it is.

**Known limitations** — stated rather than left implicit, because a gate's blind spots are part of
its contract. None of these are gate *false positives*; each is a way the gate can under-report.

- **Unparseable extensions are a green path.** Only `.json`, `.jsonl`, `.yaml`, `.yml` and `.toml`
  are graded. An eval written in any other format — a `.csv` case table, a `.md` prose suite, a
  `.py` case list — counts as an artifact but contributes no assertion, so it lands in
  `no_trigger_eval` and passes. This is a deliberate design call, not an oversight: the alternative
  gates every skill shipping a runner script or an eval README. But it means "write your evals in a
  format the auditor cannot parse" satisfies `--require-evals`, and the gate cannot distinguish
  *another shape* from *evaded*. Anyone ratcheting this gate later should close this first.
- **`evals/results/` is a bare path-component match.** Any directory named exactly `results`
  anywhere under `evals/` is treated as run output and excluded from grading, so a legitimate case
  set that happens to live in `evals/results/` is silently ungraded (and its skill reads
  `no_trigger_eval`).
- **The trigger-key set now disagrees with `skillify_check.py` in both directions.** bstack grades
  four camelCase spellings skillify does not (`shouldNotTrigger`, `shouldFire`, `shouldNotFire`,
  `negativeCase`); skillify counts eval artifacts bstack does not (files matching `*eval*` under
  `scripts/` and `tests/`, where bstack scopes strictly to `evals/`). The `_EVAL_DATA_EXTS` sets
  still match exactly. Two gates in one documented workflow drifting apart on *what counts* is a
  real hazard — the fix is to converge them, which is out of scope here.
- **`negative_case` has no positive twin.** There is no `positive_case` in the key set, so a suite
  using that spelling can only ever register its negative side and can never reach `covered` on its
  own.
- **Duplicate skill names double-count.** A skill installed under two roots is classified once per
  installation and appears twice in the per-class lists — visible on the real roster today, where
  `disambiguate` is listed twice under `covered`.
- **One JSONL file is one artifact; the same cases split one-per-file are N.** The `len(parsed)`
  figure in the reason string, and any consumer counting artifacts, therefore report differently
  for identical case content depending only on how it was packaged.
- **A prompt string under a key-polarity key cannot be told from a placeholder.** `should_fire:
  "add a permission"` and `should_fire: "<FILL ME>"` are indistinguishable, so an unfilled resolver
  template can reach `covered`. The value-polarity side has no such hole (only boolean spellings
  count there). This is the cost of accepting bare prompt strings at all, which real suites need.

**Migration** — none. Report 7 is informational by default and the exit code is unchanged unless
`--require-evals` is passed. `--json` consumers that switch on `eval_coverage.counts` see a fourth
key, `no_trigger_eval`, and each entry gains `trigger_keys`, `contradictory`, `other_assertions`
and `depth_capped`. The human report's `present_but_vacuous` section is now two indented
sub-sections under a single count line rather than one flat list; `--json` is the stable surface.

## 0.37.3 — 2026-07-29

### fix: the trigger surface claims P1-P20 and never says where to stay quiet (BRO-2031)

The frontmatter `description` is the only part of this skill the model routes on, and it
carried a `Use when:` list with **no exclusion clause at all** — while claiming `'P1'
through 'P20'` as trigger phrases. Those are twenty of the most collision-prone tokens in
an engineering workspace: "the checkout is down, this is a P1" is incident severity, and a
P2 in a tracker is a priority label. Neither is a bstack primitive.

Without a NOT-FOR clause a near-miss cannot be *authored against the artifact*: any negative
eval case would be grading a carve-out that exists only in the skill body, below the surface
the model actually receives. That is document divergence, not routing, and it is the reason
`skills/governance/bstack` still ships no prompt set.

Four exclusions, each traceable to measured evidence rather than invented:

- **incident / ticket severity labels** — the `P1`-`P20` collision above.
- **app or framework scaffolding** — `'bootstrap project'` is a claimed trigger phrase and
  matches "bootstrap a Next.js project with pnpm" word for word; bootstrap here is the
  governance metalayer.
- **editing bstack's own scripts, tests or docs** — empirically the dominant behaviour:
  1,104 Bash calls to the `bstack` CLI across 96 transcripts against 0 Skill invocations in
  the same project. None of the six declared modes is "edit bstack's source".
- **a passing mention inside another imperative** — two byte-verbatim production turns name
  `/bstack` in a list of meta-skills while the imperative asks for `/handoff` and
  `/autonomous`; both correctly did not fire.

Length is budget-checked, not guessed: the description goes 939 → 1,348 chars, against the
1,536-char per-skill render cap (`skill_evals/listing.py`), so it still renders FULL rather
than truncating mid-sentence. The measured session listing is 30,071 chars against a ~39,013
cap, so the extra 409 chars bump no other skill to BARE.

## 0.37.2 — 2026-07-28

### feat: `doctor` §26 — hook liveness across all three registration surfaces (BRO-2021)

Claude Code loads hooks from **three** places, not one:

1. project — `<workspace>/.claude/settings.json` (+ `.local`)
2. user — `~/.claude/settings.json`
3. plugin — `<plugin-root>/hooks/hooks.json`, `${CLAUDE_PLUGIN_ROOT}`-rooted (how bstack has
   shipped its own six hooks since 0.35.0)

Every check bstack had read surface 1 only. §25 additionally resolves just the **first
absolute-path token** of a command, which by construction verifies *neither* script in a wrapper
form like `bash "${CLAUDE_PLUGIN_ROOT}/hooks/bstack-hook-guard.sh" python3
"${CLAUDE_PLUGIN_ROOT}/scripts/leverage-sensor.py"` — the `${VAR}` form is not an absolute path
until it is expanded. So a hook could be registered, fire on every session, and do nothing, with
`doctor` green.

**The observed failure** (the one that motivated this): a workspace `Stop` hook whose own path
resolved fine, but which internally invoked `${BROOMVA_ROOT}/skills/bookkeeping/scripts/
bookkeeping.py` — a path that moved during a monorepo reorg. Guarded by `[ -f "$TOOL" ] || exit 0`,
it burned ~136ms at every session end doing nothing, for 8 days, silently.

**§26** resolves, for each surface, every script each command actually invokes — expanding
`${CLAUDE_PLUGIN_ROOT}`, `~`, `$HOME`/`${HOME}` — and reports the dead ones:

- **missing → GAP** (a dead hook is dead on every surface). A not-yet-installed companion skill
  under `~/.{claude,agents}/skills/<name>/` stays **info**, mirroring §25.
- **not executable → GAP only when invoked directly** (`/p/x.sh`). Under an explicit interpreter
  (`bash /p/x.sh`) the mode bit is irrelevant, so that is info — gapping it would be a false positive.
- **self-guarding commands are not defects.** The inline form some installers emit —
  `if [ -f '/p/x.sh' ] && [ -x '/p/x.sh' ]; then /bin/sh '/p/x.sh'; else cat >/dev/null; fi` —
  checks its own target before running it, so an absent target there is the *intended* no-op.
  Guarded paths are collected per-command and excluded, then reported as a count
  (`11 self-guarded (intended no-op)`).
- **unresolvable `${VAR}`** is counted, never guessed at.
- **advisory:** a live hook whose *own* internal script reference is dead (the class above). Static
  resolution of literal assignments only — no command substitution is ever evaluated — so it is
  info, never a gap, and never fails `--strict`.

New resolver: `scripts/lib/hook-liveness.py` (the parsing model + the guard carve-out are documented
in its header). New env: `BSTACK_DOCTOR_USER_SETTINGS` overrides surface 2 so tests never read the
operator's live personal settings.

### fix: §25 false-positived on self-guarding inline conditionals

§25's composite bail compared tokens **exactly**, but plain `shlex.split` glues trailing punctuation
to the preceding word: `if [ -f '/p/x.sh' ]; then …` tokenizes as `[…, "];", "then", "/p/x.sh;", …]`,
so no token equals `;`, the bail never fired, and §25 returned the path *from inside the guard* as a
HARD gap — a spurious `--strict` failure on a command whose missing target is intended. It now bails
on any token **containing** a shell operator or naming a shell keyword. §26 resolves these forms
properly instead.

### fix: the L3 stability PreToolUse hook stops narrating its own approvals

`l3-stability-pretool-hook.sh` printed `{"decision":"approve"}` on the allow path. Allow is the
default — exit 0 with empty stdout proceeds — so that JSON carried zero information while being
recorded as a context attachment on **every** `Edit`/`Write`/`MultiEdit`, the hottest tool path there
is. Both informationless approve paths (non-L3 file; non-governed workspace) now exit 0 silently.
The one approve that *says* something — the L3-mutation warning with its reason — is unchanged.

**New tests** — `tests/hook-liveness.test.sh` (13 assertions, hermetic: scratch workspace + scratch
HOME) covers all three surfaces, `${CLAUDE_PLUGIN_ROOT}` expansion, the wrapper form, the executability
split, the inner-reference advisory, and — as explicit anti-false-positive guards — the self-guarding
conditional, the `sh -c` composite, and a proof that the advisory paths add zero gaps.
`tests/hook-guard.test.sh` now asserts *silence* (exit 0 + empty stdout) on both allow paths, which is
a strictly tighter assertion than "contains approve".

### retire: `knowledge-catalog-refresh-hook.sh` — the step moves into the bridge (BRO-2021)

The P6 catalog hook is **removed from bstack**: the shipped script is deleted, and it is no longer
wired by `assets/templates/settings.json.snippet` nor deployed by `bootstrap.sh` /
`repair.sh`.

Why, on bstack's own evidence: the shipped copy resolved its dependency at
`$REPO_ROOT/skills/bookkeeping/scripts/bookkeeping.py` — **workspace-relative**, while bookkeeping
installs **globally** (`npx skills add -g` → `~/.claude/skills`, `~/.agents/skills`). That is the same
class of defect `doctor` §7 already documents as BRO-1715 bug 3. So on every workspace that did not
vendor bookkeeping in-tree, the hook was a silent no-op **by construction** — it spawned a process at
every session end and did nothing. Downstream, the same hook (with a stale post-reorg path) ran 136ms
per session for 8 days without regenerating anything.

Two Stop hooks with two cooldowns for one dependency chain was also one too many: the catalog must be
regenerated **after** the session is captured, which makes it a step in the bridge's background chain,
not a second hook racing it.

**The capability is preserved, not dropped.** `scripts/conversation-bridge-hook.sh` now runs
`bookkeeping index` at the end of its background chain — on both the richer-bridge and minimal-bridge
paths — and resolves `bookkeeping.py` from the workspace **and** the two global skill dirs, the
resolution the retired hook never had.

**`doctor` §7 now asserts the CAPABILITY, not the implementation.** It used to gap on
`scripts/knowledge-catalog-refresh-hook.sh present + executable`, which would have fired a **false gap**
on every run for any workspace that folded the step into its bridge. It now asks whether **some** Stop
hook's script actually runs `bookkeeping … index` (via `hook-liveness.py --capability`) and reports it
as info — the outcome (`docs/knowledge-index.md` fresh < 48h) remains the hard gate, so a workspace
reaching a fresh catalog through an indirection the static scan cannot see is never gapped for it.

**New test** — `tests/catalog-hook-retirement.test.sh` (9 assertions) pins both ends of the retirement:
bstack ships/wires it nowhere; **`bootstrap` and `repair --apply-all` do not resurrect it** (the vector
that silently undoes a merged deletion); the bridge carries the capability with global resolution; and
— executed, not grepped — the bridge **actually invokes `bookkeeping index`**, proven with a recording
stub planted in the global skill dir. Plus: doctor recognizes the bridge as satisfying the capability,
never gaps on the retired hook by name, and a workspace without the capability gets info with an
unchanged gap total.

**Migration** — none for §26, the §25 fix, or the L3 hook. For the retirement: a workspace that
already has the catalog hook keeps it (bstack deletes nothing from a workspace), and it simply stops
being re-deployed. To adopt the new shape, delete `scripts/knowledge-catalog-refresh-hook.sh`, drop its
`Stop` entry from `.claude/settings.json`, and re-run `bstack repair` to pick up the bridge that carries
the step.

## 0.37.1 — 2026-07-23

### fix: leverage sensors write their state JSON with a trailing newline (BRO-1973)

`leverage-sensor.py` and `leverage-ship-sensor.py` both serialized their snapshot with
`json.dump(..., indent=2)` and stopped — no POSIX trailing newline. Their sibling JSONL write
(`f.write(json.dumps(record) + "\n")`, same function) has always been correct, so the omission
was an inconsistency inside one `store()`, not a format choice.

A bstack-governed repo that **tracks** `.control/leverage-state.json` or
`.control/leverage-ship-state.json` therefore went git-dirty after *every* session, and
formatter gates (biome / ultracite / prettier) reported `Formatter would have printed …` — so
`bun run lint` failed spuriously with the repo otherwise green. Observed live in a downstream
repo where a composed-on-`main` verify failed on lint for exactly this and nothing else.

Both writes now end with `f.write("\n")`. The ship sensor's write still goes through its
tempfile + `os.replace` atomic swap; the newline is inside the swap, so a concurrent reader
never sees a partially-written file.

**New regression test** — `tests/leverage-state-trailing-newline.test.sh` runs both sensors
hermetically (no network, no `gh` auth: the ship sensor is driven with an empty repo
allowlist) and asserts every file either sensor emits into `.control/` ends with `0x0a`, still
parses as JSON, accumulates exactly one newline across repeated runs, and leaves no
`.ship-*.tmp` behind. Reverting either `f.write("\n")` turns it red.

**Migration** — none. Existing tracked state files pick up the newline on the next sensor run;
that is a one-line diff to commit once, after which the file stops moving.

## 0.37.0 — 2026-07-16

### feat: install prefers the plugin — bootstrap/repair stop hand-wiring the six plugin hooks (BRO-1929)

With the scope-safe plugin shipped (0.35.0 + 0.36.0), the installers now **prefer it**. When bstack is
present as a skills-dir plugin (`.claude-plugin/plugin.json` under `~/.agents/skills/bstack` or
`~/.claude/skills/bstack`), `bstack bootstrap` / `onboard` / `repair`:

- **enable `bstack@skills-dir`** host-scope (idempotent write of `enabledPlugins` in `~/.claude/settings.json`), and
- **skip hand-wiring the six hooks the plugin provides** — `bstack-autoupdate`, `knowledge-wakeup`,
  `autonomous-posture`, `arc-continuation`, `leverage-sensor`, `l3-stability-pretool` — into the
  workspace `.claude/settings.json`, and
- **migrate away any already-wired copy** of those six, so a machine that adopts the plugin and then
  re-runs bootstrap/repair no longer **double-fires** (two `leverage-sensor` writers racing; the L3
  budget double-counted). The hazard existed because the plugin's `${CLAUDE_PLUGIN_ROOT}` paths and the
  snippet's `$BSTACK_REPO` paths differ, so the old name-only dedup never caught the overlap.

Non-plugin hooks stay hand-wired exactly as before: `control-gate` (P2), `conversation-bridge` (P1),
`knowledge-catalog-refresh` (P6), `skill-freshness` (P7), `auth-preflight`, and the `role-x` hooks.

Design notes:
- **New `scripts/lib/plugin-preference.sh`** is the single source of truth: plugin detection
  (`bstack_plugin_preferred`), enablement (`bstack_enable_plugin` / `bstack_plugin_enabled`), and the
  canonical six-basename set (kept in sync with `hooks/hooks.json`).
- `install-l3-stability.sh` skips the L3-G0 `PreToolUse` merge and `install-rcs-stability.sh` skips the
  `leverage-sensor` Stop merge when the plugin is enabled host-scope — each self-determines from the
  persisted enable-state (`bstack_plugin_enabled`, the single source of truth), so even a direct
  invocation is double-fire-safe. Their other work (pre-commit G1, GH Actions, `rcs-parameters.toml`,
  the audit dir) is unchanged. `onboard` is covered transitively (it runs bootstrap, which enables the
  plugin, before its own RCS wiring).
- `bstack doctor` §23/§24 now count a plugin-provided `loop-sensor` / `arc-continuation` /
  `autonomous-posture` as satisfied instead of gapping them as "not wired".
- The create-or-merge is **matcher-scoped**: `control-gate` (P2 Gate) is wired under three `PreToolUse`
  matchers (`Bash`/`Write`/`Edit`), so the hook-dedup keys on `(matcher, basename)` — a basename-only
  check would collapse the three into one and silently drop the `Write`/`Edit` gates on a fresh install.
  Hook-name extraction preserves spaces inside the install path.
- **Escape hatch:** `BSTACK_NO_PLUGIN=1` forces the legacy hand-wire path (e.g. Claude Code < 2.1.154
  that ignores `defaultEnabled`); in that mode the installer also **disables** the plugin
  (`enabledPlugins=false`) before hand-wiring, so a previously-adopted machine doesn't double-fire. No
  manifest or no `python3` → legacy path automatically (plugin never enabled → hand-wiring is correct).

Covered by `tests/plugin-preference.test.sh` (15 cases: detection, basename membership, idempotent
enable, real `bootstrap` in preferred / migration / fallback / `BSTACK_NO_PLUGIN` modes, and the
all-three-`control-gate`-matchers invariant). No behavior change for an install without the plugin manifest.

## 0.36.0 — 2026-07-16

### feat: plugin hooks stay scope-safe outside a bstack workspace — good-citizen global plugin (BRO-1926)

The bstack plugin loads at **personal scope** (`~/.claude/skills/bstack`), so once a workspace enables
`bstack@skills-dir` its hooks fire in **every** Claude Code session — including non-bstack repos. Two
hooks write `<workspace>/.control/`: the Stop `leverage-sensor.py` (`os.makedirs(..., exist_ok=True)` +
writes `leverage-*.json`), and the SessionStart `knowledge-wakeup-hook.sh` (runs `leverage-ship-sensor.py`,
which writes `leverage-ship-state.json`). `l3-stability-pretool` also logs to `.control/audit/` on
L3-file edits. Left unguarded, the global plugin would litter `.control/` into unrelated repos (e.g. a
client repo) every session.

Fixes, matched to how each hook actually behaves:

- **New `hooks/bstack-hook-guard.sh`** wraps only the two workspace-`.control` **writers**
  (`knowledge-wakeup`, `leverage-sensor`) — both fire once per SessionStart/Stop. It no-ops the hook
  (silent `exit 0`) when the workspace has no `.control/` dir. `exec`s the real script by full path, so
  exit codes, stdout, and sibling `$0`/`dirname` resolution pass through transparently.
- **`arc-continuation` + `autonomous-posture` run unwrapped.** They are session-scoped (arc state lives
  at `~/.config/broomva/autonomous/`, cwd-independent), self-guarding (no-op without an active arc), and
  write nothing to `<workspace>/.control`. Routing them through a cwd-`.control` gate would
  *false-negative* the loop-stall / posture logic when cwd is a nested non-governed git repo (caught by
  the P20 review) — for zero pollution benefit.
- **`l3-stability-pretool` is source-guarded** internally: it approves without creating `.control/audit`
  when the workspace is not bstack-governed. This adds **no** per-edit `git` cost (the check is reached
  only for L3-file edits, after the fast non-L3 approve path).
- `bstack-autoupdate-hook.sh` stays **unguarded** — it keeps the install fresh and is workspace-agnostic.

Covered by `tests/hook-guard.test.sh` (7 cases incl. exit-code propagation, stdout passthrough, and the
l3 source-guard both ways). No behavior change in a bstack workspace (`.control/` always present there).
This makes the personal-scope plugin (0.35.0) a good citizen in non-bstack repos — the prerequisite for
adopting it in place of hand-wired `settings.json` hooks (BRO-1926 Phase 2).

## 0.35.0 — 2026-07-16

### feat: bstack ships as a Claude Code plugin — installer-immune hooks (BRO-1926)

bstack now carries a plugin manifest (`.claude-plugin/plugin.json` + `.claude-plugin/marketplace.json`)
and `hooks/hooks.json`, so its six governance hooks load as a **Claude Code plugin** instead of being
hand-wired as absolute paths in every consuming workspace's `settings.json`. When vendored under
`~/.claude/skills/bstack/` the plugin auto-loads as `bstack@skills-dir` (Claude Code ≥ 2.1.x); it is
also marketplace-installable via `claude plugin marketplace add broomva/bstack`.

**Why.** The six hooks previously pointed at `~/.claude/skills/bstack/scripts/*.sh`, under the
skills-CLI-managed directory. A `npx skills update` that re-pulls the primer-only monorepo `bstack`
skill (`skills/governance/bstack/`, intentionally SKILL.md-only) strips `scripts/`/`bin/` and breaks
all six hooks with `No such file or directory`. As a plugin, hook `command`s self-locate via
`${CLAUDE_PLUGIN_ROOT}`, the checkout is structurally invisible to the vercel-labs skills CLI, and the
unit is versioned + marketplace-installable. (Distinct from vercel-labs/skills#1523, the repo-root
sibling-drop bug fixed in skills@1.5.18 — bstack's clobber came from the primer-only monorepo source,
not #1523.)

**Hooks provided** (event → script, `${CLAUDE_PLUGIN_ROOT}`-relative):

- `SessionStart` → `knowledge-wakeup-hook.sh` (Bookkeeping P6), `bstack-autoupdate-hook.sh` (Freshness P7)
- `Stop` → `arc-continuation-hook.sh` (Orchestrate P19), `leverage-sensor.py --throttle 21600` (loop-sensor)
- `UserPromptSubmit` → `autonomous-posture-hook.sh` (Orchestrate P19)
- `PreToolUse` [`Edit|Write|MultiEdit`] → `l3-stability-pretool-hook.sh` (L3-G0 gate)

**Ships disabled — hooks do not fire until you enable it.** A skills-directory plugin *auto-loads on
presence* (`bstack@skills-dir`, no install step) the next session bstack is vendored under
`~/.claude/skills/`. To keep that from silently double-firing the still-present `settings.json` snippet
hooks, this plugin sets **`defaultEnabled: false`** (in both `plugin.json` and the marketplace entry):
it loads but stays **disabled** until you run `claude plugin enable bstack@skills-dir` (or `/plugin`).
The existing `assets/templates/settings.json.snippet` wiring is untouched, so nothing changes for any
install until you deliberately opt in.

> **Client-version floor.** `defaultEnabled` is honored on **Claude Code ≥ 2.1.154**; earlier clients
> ignore it and enable the plugin on presence. `source: "."` (plugin at marketplace root) needs
> **≥ 2.1.196**. On an older client, adopt by removing the snippet hooks *first* (see Migration).

### Migration

None required — existing installs keep working via the `settings.json` snippet, and the plugin ships
disabled. To **adopt** the plugin on a workspace (do all three in one change):

1. Ensure the vendored bstack carries this version (git-clone swap into `~/.claude/skills/bstack`, or
   `claude plugin marketplace add broomva/bstack && claude plugin install bstack@bstack`).
2. `claude plugin enable bstack@skills-dir` — this is the gate; it also writes `enabledPlugins`, which
   persists across future updates.
3. **Delete the six bstack hook entries from that workspace's `settings.json`** in the same change.
   Running both the plugin (once enabled) and the snippet fires every hook twice — concretely: two
   `leverage-sensor.py` writers race on `.control/leverage-state.json`, and `l3-stability-pretool-hook`
   double-counts the L3 rate budget.

Two things to verify on the first session after enabling:
- **Stop ordering** — `arc-continuation-hook.sh` expects to run *after* the workspace's own capture
  hooks (`conversation-bridge`, `knowledge-catalog`); plugin-vs-settings.json Stop ordering is not
  guaranteed, so confirm capture still happens first.
- **Side effects of enabling** — the plugin root also carries `SKILL.md` (loads as the `bstack` plugin
  skill) and `bin/` (added to the Bash PATH while enabled).

`bstack bootstrap`/`repair` will perform this snippet→plugin swap atomically in a follow-up (BRO-1926
Phase 3), which is also the fix for clients below the `defaultEnabled` floor.

## 0.34.1 — 2026-07-06

### fix: doctor §25 crashed under macOS system bash 3.2 — backtick in a $()-nested quoted heredoc (BRO-1718)

v0.34.0's §25 (`script_path()` python heredoc) carried a literal backtick in the shell-operator
blacklist tuple — plus four more in the surrounding python comments. The heredoc delimiter is quoted
(`<<'PYEOF'`), but the block lives inside `$( ... )` command substitution, and **bash 3.2's `$()`
pre-parser dies on backticks there even when the delimiter is quoted** (a known 3.2 parser bug):

```
doctor.sh: line 1354: unexpected EOF while looking for matching ``'
doctor.sh: line 1426: syntax error: unexpected end of file
```

Doctor died mid-run at §25 with no verdict. The shebang is `#!/bin/bash`, which on stock macOS *is*
bash 3.2 — so **any fresh-install user without homebrew bash got a dead doctor**, hours after
BRO-1715 shipped the fresh-install fix. Every verification layer missed it because every layer
resolves bash from a modern PATH (the `bstack` wrapper's `exec bash`, ubuntu CI, and the test suite's
`bash "$t"` invocations — all bash ≥ 5). The one path nobody exercised was the **delivery interface**:
direct shebang execution. Four "independent" green gates shared a single unexamined premise
(bash ≥ 4) — the infrastructure-layer instance of `pattern/shared-assumption-drift`, sibling of
0.34.0's `pattern/self-hosting-vacuous-pass`.

### Fixed

- **All 5 backticks removed from the §25 heredoc body** — the operator tuple now uses `chr(96)`
  (behaviorally identical membership test, empirically verified); the 4 comment backticks became
  plain quotes; an NB comment in the body documents the constraint for future editors. `doctor.sh`
  contains no bash-4-only runtime constructs, so with the parse fixed it is fully bash-3.2-clean:
  direct shebang execution under 3.2.57 now runs all 25 sections to a verdict (verified against the
  self-hosting workspace — same section-by-section output as bash 5.3).

### Added

- **`tests/bash32-parse-safety.test.sh`** — the class guard, proven RED on 0.34.0 (flags exactly the
  five doctor.sh lines + the parse failure) → GREEN here. Assertion 1 (deterministic on every
  platform, including ubuntu CI): no literal backtick inside any quoted-heredoc body opened inside an
  unclosed `$(`/`<(` on the same line, scanning `scripts/`, `tests/`, and `bin/`. Standalone heredocs
  (`python3 - <<'PY'` as a bare command) are parse-safe in 3.2 and deliberately not flagged
  (compute-arc-status.sh et al. carry them today and parse fine). Known residual: a heredoc opened on
  a later line than its enclosing `$(` is not caught statically — Assertion 2 backstops it on macOS.
  Assertion 2: `/bin/bash -n` must parse every `scripts/` + `tests/` script and bash-shebang `bin/*`
  — under the **system** bash, which on macOS dev machines is a real 3.2, making the local suite
  exercise the delivery interface CI's ubuntu image cannot.

### Notes

- **The P20 cross-review round was load-bearing, twice.** The first version of the guard itself
  carried a literal backtick inside its own `$()`-nested heredoc (the scanner's comparison line) —
  the guard embodied the bug it polices and was unparseable on the exact machines it protects
  (caught adversarially at 6/10; fix round applied; `tests/` added to the guard's own scan scope).
  Fixing that surfaced the fuller truth: bash 3.2's `$()` pre-parser dies not only on backticks but
  also on **unbalanced quotes** and reacts to dollar-paren openers in raw heredoc body text — so the
  scanner now builds every parser-hostile character via `chr()` and the heredoc-body rule is
  documented in both files: no backticks, no unbalanced quotes, no bare command-substitution openers.
- Considered and rejected: a `BASH_VERSINFO` re-exec guard at the top of doctor.sh. It would mask the
  class (silently upgrading to a newer bash when available) rather than keep the script honest on the
  interpreter its shebang declares; and with zero bash-4-isms in the file, 3.2 compatibility is the
  cheaper invariant to hold.

## 0.34.0 — 2026-07-06

### fix: fresh-install portability — the self-improving/autonomy layer was silently ~/broomva-hosted (BRO-1715)

bstack's **discipline** harness (governance files, P1/P2/P6/P7 hooks) transplanted cleanly to a fresh non-`~/broomva` workspace, but its **self-improving / autonomy** layer did not: four packaging bugs made a fresh `git clone bstack && bstack bootstrap` install *look* healthy while the control loop was dead on arrival. The all-green in `~/broomva` was a self-hosting artifact — `~/broomva` *is* the bstack monorepo, so it is the one workspace that passes vacuously. The fix ships with a hermetic repro (`tests/fresh-install-portability.test.sh`) that bootstraps into an empty scratch workspace and asserts all four failures — RED before, GREEN after — so CI proves portability thereafter.

### Fixed

- **Bug 1 — five loop/autonomy hooks dangled (the loop actuation wire was dead).** `settings.json.snippet` wired `bstack-autoupdate`, `knowledge-wakeup` (the self-improvement loop's SessionStart actuation wire), `auth-preflight`, `autonomous-posture`, and `arc-continuation` under `${BROOMVA_HOME}/.claude/skills/bstack/scripts/` — a directory **no** install step creates. bstack installs by **git-clone**, never as a global `npx skills add` skill (a repo-root install drops sibling dirs, upstream `skills#1523`), so it is never at `~/.claude/skills/bstack/`. Every one of the five dangled, and the BRO-1707 ship-signal that rides `knowledge-wakeup` died with it. **Re-rooted all five at `$BSTACK_REPO/scripts/`** — the same substitution `install-rcs-stability.sh` already bakes for the loop-sensor Stop hook, and the only root where each hook's `SELF_DIR`-relative siblings (`leverage-sensor.py`, `leverage-ship-sensor.py`, `autonomous-arc.sh`) co-locate. `bootstrap.sh` (Phase 3) **and** `repair.sh` (which duplicates the snippet merge) now substitute `$BSTACK_REPO` alongside `${BROOMVA_WORKSPACE}`/`${BROOMVA_HOME}`.
- **Bug 2 — the loop ran referenceless.** `.control/leverage-setpoints.yaml` (the reference signal r0 that `leverage-sensor.py` measures against) was never seeded by any install step, so the sensor fell back to empty metrics and doctor §23 could never certify closure. `bootstrap.sh` Phase 2 now scaffolds it from `assets/templates/leverage-setpoints.yaml` (idempotent, never overwrites, `authored_by: bstack-default` left for the human to sign). The wizard (`onboard.sh`) inherits it via bootstrap.
- **Bug 3 — doctor §7 false-RED for globally-installed skills.** It checked workspace-relative `skills/<name>/scripts/*.py`, but P6/P9/P12 install **globally** (`npx skills add -g` → `~/.claude/skills` + `~/.agents/skills`). Every non-self-hosting install false-RED'd P6/P9/P12. §7 now also resolves the global skill dirs (mirrors the existing `/kg` global-dir check).
- **Bug 4 — doctor false-GREEN off-broomva.** `WORKSPACE` defaulted to `$HOME/broomva`, so a bare `bstack doctor` from an unrelated directory silently audited the healthy self-hosting `~/broomva` and reported compliant. doctor now resolves the workspace via the shared resolver (`scripts/lib/resolve-workspace.sh`: env → cwd-is-workspace → `~/.bstack` config → cwd) and, if resolution lands on a non-workspace, **fails loud** (exit 3) rather than defaulting — "nothing to audit" is a hard error, distinct from the soft gaps a normal run exits 0 on. (Side effect: the CI `doctor` job, which scaffolds `.control/policy.yaml` into `$PWD` and ran with no `BROOMVA_WORKSPACE`, previously exited 0 *vacuously* on the `$HOME/broomva` default — it now actually lints the checkout.)

### Added

- **doctor §25 — Wired hook command resolution.** Every wiring check greps that a hook is wired *by name* (§24-style) but never that its command *resolves*; that is exactly how Bug 1 stayed silent. §25 resolves every wired hook command (interpreter/flag/env-assignment-aware path extraction, so `python3 /a/b.py` checks `/a/b.py`, not `python3`): a bstack-shipped command that dangles is a **hard gap**; a not-yet-installed companion skill (`~/.{claude,agents}/skills/<name>`, name ≠ `bstack`) is a **soft info**, fresh-aware per §23's soft-vs-hard nuance.
- **`tests/fresh-install-portability.test.sh`** — hermetic (no network, no `gh`, isolated `$HOME`): bootstraps into an empty scratch workspace and asserts (1) every bstack-shipped hook command resolves, (2) `leverage-setpoints.yaml` is seeded with non-empty metrics, (3) doctor OKs P6/P9/P12 from the global skill dirs, (4) doctor fails loud off-broomva, (5) §25 hard-gaps an injected dangling hook.

### Notes

- **Migration for existing installs:** re-run `bstack repair` to re-root the five hooks and seed `leverage-setpoints.yaml`. A workspace whose live `.claude/settings.json` still carries the old `~/.claude/skills/bstack/scripts/` paths will now surface them as §25 hard gaps (a true finding — those hooks were dead).
- **Scope:** packaging only — no primitive added, no governance rule changed. This is the merged-PR ship-signal the m6 governor rewards, not a meta edit.

## 0.33.0 — 2026-07-05

### feat: re-base the m6 leverage governor on an exogenous merged-PR ship-signal — SHADOW (BRO-1707)

The m6 anti-capture governor classified sessions as meta/product by *edited file path* over transcripts. Two weaknesses: **(a) gameable** — one product-path edit flips a whole session to "product" without shipping anything; **(b) proxy** — an edit is not a merge, and it doesn't know if CI passed / it shipped / it was reverted. This release adds an **exogenous ship-signal** that re-bases the meta/product signal on **merged pull requests**, run in **shadow mode** (measured + logged, actuating on nothing) until its distribution is calibrated.

A 9-agent design workflow (inventory → 3-approach design panel → adversarial red-team) drove the design. The red-team's decisive finding: "merged-green PR" is **not** strongly exogenous on self-owned repos — the agent authors the CI workflows and `main` is unprotected on genesis + bstack (verified 404), so "green" is agent-influenceable. Hence: full CI credit is capped for self-modified-gate PRs, and the promotion of this signal to *actuate* is gated on enforcing the CICD gates first (BRO-1709).

### Added

- **`scripts/leverage-ship-sensor.py`** — the exogenous ship-signal. Enumerates agent-authored merged PRs across a repo allowlist (`gh pr list`, one bounded call per repo), classifies each by **fractional diff file-share** across product/meta path families, and sums **unit-weighted** ship-value (1 per PR). This kills both weaknesses by construction: unit-weighting defeats size-padding; fractional classification defeats the single-file flip (one product file in a 9-file meta PR = 0.1, not the whole unit) and makes PR-splitting ratio-neutral. Signals are structural (merge event, `author.login`/`is_bot`, file paths, `statusCheckRollup` conclusion) — never agent-set labels/subjects. Author allowlist + repo allowlist keep teammate/upstream throughput out (h ⟂ U). A PR that modified its own `.github/workflows/*` is capped at the ungated tier (can't grant full credit for a gate it just authored). Graceful degradation: any `gh` failure → repo flagged in `errors`; all-fail → `gh_ok:false` + null signal (never fabricates a 0). Writes `.control/leverage-ship-state.json`.
- **`tests/ship-signal.test.sh`** — 21 hermetic assertions (fixture-driven, no gh/yaml): fractional classification, unit-weighting, author/bot exclusion, CI + self-modified-gate tiering, degenerate inputs, the shadow-merge is non-actuating (never `worst`, status `no_setpoint`), staleness cutoff, and the l3 guard (setpoints now protected + the malformed-JSON bugfix).

### Changed

- **`scripts/leverage-sensor.py`** — `merge_ship_shadow()` merges the ship-signal as metric `m6s_meta_work_ship_ratio` when `.control/leverage-ship-state.json` is fresh (<48h). `metric_id()` → `m6s` has no setpoint, so `evaluate()` marks it `no_setpoint` — it is measured but **never graded, ranked as `worst`, or surfaced in the SessionStart nudge**. Any error leaves the sensor untouched. (The m1–m6 path, closure verdict, and the `--brief` contract are unchanged.)
- **`scripts/knowledge-wakeup-hook.sh`** — refreshes the ship-signal in the **background** (throttled 24h, fail-silent) so calibration data accrues during normal use without ever blocking session start.
- **`scripts/l3-stability-pretool-hook.sh`** — extends L3 protection to the governor's own dial (`.control/leverage-setpoints.yaml`) + the sensors (`leverage-sensor.py`, `leverage-ship-sensor.py`) — an agent must not silently retune the metric that watches it. Also fixes a pre-existing malformed-JSON bug where the audit row emitted `"tool_name":"tool_name":"Edit"` (the grep captured the whole key:value pair).
- **`assets/templates/leverage-setpoints.yaml`** — adds the `ship_signal:` config block (repo allowlist, author allowlist, tier weights, `shadow:true`) and rewrites the m6 actuator message to state the *corrective input* (merge an agent-authored product PR) and the ~7d trailing-window lag — not just "freeze" (which is only anti-windup; waiting/fresh-session move m6 by nothing).

### Notes

- **Shadow only** — `m6s` actuates on nothing this release. Live smoke: m6s = 0.625 over 14d (bstack meta + broomva.tech product), close to the current session-ratio 0.667 but derived from validated merged PRs. Promotion to an actuating `m6` setpoint + per-surface normalization is **BRO-1709**, gated on enforcing branch protection + required checks + workflow attestation so CI-green becomes genuinely exogenous.
- **P20 hardening** (3-lens cross-model gate, all PASS — correctness 7.5 / shadow-safety 9 / gaming 7): fail-**closed** author allowlist (a missing/mistyped key yields a null signal, never silently counts teammates); the green gate now reads StatusContext `.state` (external CI like Vercel — reading `.conclusion` alone false-greened a failed status check) and treats pending/`STALE` as non-green; product-precedence mutual-exclusion for dual-family paths; self-CI detection broadened to `.github/(workflows|actions)/`; atomic state write (temp+`os.replace`) for the background-write vs Stop-read race. **Known limits explicitly tracked on BRO-1709** (they need the enforced gate, not this shadow release): PR-split inflation — the unit is the PR and PR-count is agent-controlled, so splitting one pure-product PR into N multiplies its credit — and the weaken-then-harvest CI attack.
- **L3 budget**: adding `leverage-setpoints.yaml` + the sensors to the l3-stability path list means editing them consumes the 1/day L3 stability budget — a sensor re-tune will surface as `l3_unstable` in `compute-budget-status.sh`. That is correct semantics (governor edits are L3 mutations), not a regression; the malformed-JSON fix is what makes these rows count at all (they were silently dropped before).

## 0.32.0 — 2026-07-05

### feat: loop-stall rejection hooks — the Tier-1 autonomy-spine flagship (BRO-1700)

The #1-ranked finding of the July-1 session-leverage audit: an autonomous arc returns control it should keep (~180 continue-nudges across 64 sessions; documented 4h13m + 5h29m of dead wall-clock on rate-limit kills; 24 "No response requested." mid-arc stops; "/autonomous" manually re-stamped 143×). The leverage loop (v0.30.0) *measures* this as m1; this release ships the *actuator* the m1 setpoint already names — the machine-checkable core, keyed on one session-scoped arc file (`~/.config/broomva/autonomous/<session_id>.arc`) so the pieces compose instead of bolting on separately.

Hardened by a cross-model adversarial P20 pass (3 diverse lenses) before merge — the round-2 fixes below (drain-retry, tight predicate, auto-release, consecutive cap, flock, staleness) each closed a reproduced defect.

### Added

- **`scripts/autonomous-arc.sh`** — the shared arc-state substrate (`set|next|complete|status|active|get|bump|reset|try-block`). One JSON file per session; the complete-sentinel (`active:false`) is a false-positive guard. Writes are serialized (`flock` on a sidecar) and land atomically (`mkstemp`+`os.replace`), so a concurrent Stop-bump and UserPromptSubmit-set can never corrupt or lose an update. `try-block` is the atomic runaway guard: it blocks iff `reconcile_count` (consecutive stalls) AND `total_blocks` (lifetime, never reset) are both under their caps. An arc older than `BROOMVA_ARC_STALE_SECONDS` (default 8h) reads as inactive — a never-completed arc cannot fight the user forever.
- **`scripts/autonomous-posture-hook.sh`** (UserPromptSubmit) — self-bootstraps the arc on a `/autonomous` invocation **only if none is active** (so re-typing `/autonomous` mid-arc does not reset the stall counter), then re-stamps one sticky-posture line each turn so the autonomous stance does not decay. Closes disturbance #5.
- **`scripts/arc-continuation-hook.sh`** (Stop) — the m1 core, designed **bias-to-safety** because the failure modes are asymmetric: a false positive (force-continue a legitimate stop) fights the user, while a false negative (miss a stall) just costs one manual nudge. So it blocks on **only the two unambiguous no-ops** — an empty final turn, or the literal `No response requested.` sentinel as the whole message (anchored, not a substring search) — and accepts every false negative. Correctness properties: an **identity-based drain-retry** waits for a *real yield* (a text/tool entry whose signature differs from hook-start), **skipping thinking-only entries** — CC writes each extended-thinking block as its own assistant entry flushed ~125ms *after* Stop (BRO-1616), and a thinking-only entry is never treated as an empty no-op; a **consecutive** cap (`reconcile_count<2`, reset on a productive turn only when *not* in a hook-continuation chain per `stop_hook_active`) **and** a **lifetime** cap (`total_blocks<5`, never reset) so an interleaved-trivial-tool loop still terminates; and **auto-release** on a completion-dominant final message (leading-anchored, so a mid-arc "the first task is complete…" cannot prematurely release). Closes disturbances #3/#4.
- **`tests/loop-stall-hooks.test.sh`** — 46 assertions: the arc lifecycle + `try-block`, the bias-to-safety predicate (empty/exact-sentinel→block; wrapped-sentinel/substantive-mention/ack/ok/got-it/done/tool-use/completion/inactive→silent), thinking-only entries never force-continued (+ drain skips a thinking intermediate), the identity drain-retry race, auto-release vs mid-arc mention, the consecutive cap with in-chain suppression, the lifetime cap, staleness, flock concurrency (8 parallel bumps → no lost updates), set-if-absent, and the snippet wiring.
- **`doctor` §24** — reports loop-stall hook wiring + active-arc count.

### Changed

- **`assets/templates/settings.json.snippet`** — wires the posture hook (UserPromptSubmit, after role-x) and the continuation hook (Stop, after bridge+catalog so capture still happens before any block decision).

### Deferred (tracked, not in this release)

- **Sequencing-question ban** (disturbance #2) — reasoning-enforced classification (a hard PreToolUse deny would false-block the 3 legitimate mid-arc pauses), so it lands as prose in the `/autonomous` SKILL.md, not a bstack hook (skills-monorepo PR, BRO-1700 Wave-1 #3).
- **Live limit-auto-resume + the log-only calibration probe** (disturbance #1) — the probe was dropped from this release after the P20 review showed a raw-tail regex self-pollutes (any session *discussing* rate limits logs itself as a candidate), defeating its calibration goal. Deferred until it can be gated on a genuine terminal-error transcript shape (BRO-1700).

## 0.31.0 — 2026-07-05

### chore: close the loop's mechanical loose ends — retire the fake l0/l1 sensor + auth pre-flight (BRO-1697)

Follow-up to v0.30.0 (loop closure). Finishes the deferred cleanup and adds a session-hygiene guard.

### Changed

- **Retired the fake l0/l1 sensor.** `scripts/l0-tool-audit-hook.sh` (logged `latency_ms` — 100% null) and `scripts/l1-reflex-audit-hook.sh` (read `tool_call_count` — 100% zero, then grepped the agent's own prose) are now **no-op deprecation stubs**: they drain stdin and exit 0 so any workspace still wiring them from a pre-v0.30.0 install gets a clean exit instead of a missing-file error (a future release deletes them). They no longer write fake audit rows.
- **`doctor` §16 (L0 plant) and §17 (L1 reflex) are re-sourced** from the leverage-sensor's `.control/leverage-state.json` (m2/m3/m4 for L0, m1 for L1) instead of the retired logs — so they show real transcript-derived numbers and drop the misleading "wire the hook" nudge. §18 (L2 promotion, reads `l2-promotions.jsonl`) is unchanged; `compute-lambda` reads static `rcs-parameters.toml`, never the logs, so it is unaffected.

### Added

- **`scripts/auth-preflight-hook.sh`** (SessionStart) — warns (never blocks) if `gh` is unauthenticated, so an autonomous arc learns it at session start rather than dying on the push/PR step after the work is done. Minimal (gh only) per rule-of-three. Wired in `settings.json.snippet`.
- **`tests/loop-retirement.test.sh`** — asserts the stubs are silent no-ops writing no audit rows, doctor dropped the `L0_LOG`/`L1_LOG` reads, and the auth pre-flight warns-without-blocking + is wired.

### Deferred (tracked, not in this release)

- **m4 allowlist default** — deferred: a proper `permissions.allow` default needs the bootstrap merger extended to merge top-level keys (it currently merges only `.hooks`), and it changes the user's permission posture (a decision best made with the user present). Real-workspace m4 is 0.02/session (far below the 0.50 target), so it is not an active problem. (BRO-1697)
- **Read-before-Edit guard** — determined redundant: Claude Code already enforces read-before-edit natively (that native block *is* what m3 measures), and the loop already injects the m3 gap via the SessionStart wire; a bstack PreToolUse hook would duplicate the native guard without adding signal.
- **Dither / persistent-excitation channel** — the deepest gap; design-first (touches L3, λ₃≈0.006). Tracked as BRO-1698 with a design spec.

### Known adjacency (disclosed, tracked as BRO-1699)

- `compute-budget-status.sh` (feeding doctor §19 multi-layer composite health) **still reads** the now-retired `l0-tools`/`l1-reflexes` logs for its L0/L1 *observed* overlay. With the stubs those read empty, so §19's L0/L1 overlay defaults to `stable` regardless. This is graceful (no crash, exit 0, nothing in CI invokes it) and the composite ω = min λᵢ (from static `rcs-parameters.toml`) is unaffected and correct — but it is a residual dead-log read (the real L0/L1 signal is in §16/§17/§23). Repointing the overlay at `leverage-state.json` is tracked in BRO-1699. Flagged here rather than left silent (P20 review).

### Notes

- Primitive count unchanged (**20**). `VERSION` 0.30.0 → 0.31.0. Full `tests/*.test.sh` + canary green; dogfooded against real `~/broomva` (§16/§17 render live metrics).

## 0.30.0 — 2026-07-04

### feat: close the self-improvement loop end-to-end across RCS L0–L3 (BRO-1696)

bstack shipped a control loop that only *looked* closed. The two audit sensors read
fields Claude Code never emits — `l0-tool-audit` keyed on `tool_result.latency_ms`
(100% null), `l1-reflex-audit` on `tool_call_count` (100% zero, then it grepped the
agent's own prose, so the sensor was correlated with the controller it graded). The
SessionStart wire called `bookkeeping wakeup`, a subcommand that never existed, so the
actuation channel emitted **0 bytes every session**. And `doctor` §23 certified the loop
as "wired + running + closing" by checking only that an audit file *existed* and was
recent — so a 100%-null sensor passed. Sensor faked, wire absent, checker blind: an
**open loop wearing a closed loop's clothes**.

This replaces all three with a real, transcript-derived loop whose verifier is causally
independent of what it grades (`h ⟂ U`).

### Added

- **`scripts/leverage-sensor.py`** — the real sensor `h`. Reads raw session transcripts
  (`message.content[].type`, `tool_result.is_error` — facts the agent cannot fake) and
  derives 6 metrics, each tagged by RCS recursion level: **L0** tool-error-rate /
  read-before-edit-rate / permission-bypass · **L1** continue-nudges-per-session · **L2**
  kg-load-rate · **L3** meta-work-session-ratio (the anti-capture governor). Workspace and
  Claude Code transcript dir are *derived*, not hardcoded, so it runs in any workspace.
  `--closure` emits a machine-readable per-level verdict and exits non-zero if the loop is
  open (CI/doctor gate). `--brief`/`--cached`/`--throttle` power the fast hook paths.
- **`scripts/knowledge-wakeup-hook.sh`** — the actuation wire `U`. SessionStart injects the
  worst-gap metric + its named corrective actuator (and any not-closed / unsigned-reference
  warning) into the new context. Replaces the phantom `bookkeeping wakeup` call.
- **`assets/templates/leverage-setpoints.yaml`** — the reference `r`, one setpoint per
  metric with `level:`, `direction:`, `target`/`alert`, and a named `actuator`. Ships
  `authored_by: bstack-default` — until a human signs `r0`, the sensor + doctor report
  `reference_authored: false` (endogenous-reference-contamination: a reference the agent
  authored makes "converged" and "drifted" the same event; signing r0 restores causal priority).
- **`tests/loop-closure.test.sh`** — CI regression: a fixture with a live signal at every
  RCS level proves closure PASSES (sensor_live + levels_closed L0–L3) and a 0-session dead
  sensor proves it FAILS (`--closure` exits non-zero) — the un-blinding, machine-checked.

### Changed

- **`scripts/doctor.sh` §23** is now **content-aware**. It reads the sensor's own per-level
  closure verdict instead of checking file existence: a dead sensor (all metrics null over 0
  sessions) is a **gap**, a level with no live metric is a **gap**, and a `bstack-default`
  reference raises a causal-priority warning. Legacy `L0-audit`/`L1-audit` wiring is detected
  and flagged for migration.
- **`assets/templates/settings.json.multi-layer-hooks.snippet`** wires the real `loop-sensor`
  at Stop (throttled ≤6h) instead of the fake PostToolUse/Stop audit hooks;
  **`settings.json.snippet`** adds the `loop-wire` at SessionStart.
- **`scripts/install-rcs-stability.sh`** substitutes `${BROOMVA_WORKSPACE}`/`${BROOMVA_HOME}`
  (not just `$BSTACK_REPO`) when merging the snippet.
- **`tests/canary/01-fresh-bootstrap.test.sh`** asserts the new `loop-sensor` + `loop-wire`
  markers; **`references/new-workspace-flow.md`** documents the real sensor, wire, and §23.

### Notes

- The fake `scripts/l0-tool-audit-hook.sh` / `l1-reflex-audit-hook.sh` remain on disk (no
  longer wired) for backward compatibility with workspaces that already reference them; they
  are superseded and a future release removes them. `compute-lambda`/§16–§18 still read the
  legacy audit logs and degrade to "no data" on new installs — repointing them at the leverage
  sensor is a tracked follow-up.
- Dogfooded (P11): sensor verified live against real `~/broomva` transcripts (all 4 levels
  live); §23 verified to PASS a real loop and FAIL a dead sensor; shellcheck + JSON-validate +
  full `tests/*.test.sh` green. Primitive count unchanged (**20**). `VERSION` 0.29.2 → 0.30.0.
- **Cross-review hardening (P20).** A cross-model adversarial pass found three real defects,
  each now fixed with a regression test encoding the exact failing scenario: (1) the transcript
  path-mangle kept `_`, but Claude Code hyphenates it — any workspace with an underscore
  (`sde_vault`) globbed 0 files → false "sensor DEAD" forever; now `[^A-Za-z0-9]`. (2) `sensor_live`
  was vacuously `sessions>0` because rate metrics return `0.0` (never null), so a wholesale-misread
  parser (the original bug's *shape*) passed green; liveness now gates on positive raw structural
  event counts, and the test feeds a populated-but-blind fixture. (3) m5 stringified the whole tool
  input, so a `Grep(pattern="knowledge")` search counted as a kg-load (h⟂U leak); it now matches
  path-bearing fields only (real-data m5 0.585 → 0.5). Also: the Stop sensor and SessionStart wire
  now resolve the workspace the same way (git toplevel), fixing a worktree state-file divergence.

## 0.29.2 — 2026-07-01

### fix: self-warning banner makes the skills.sh partial-install self-diagnosing (BRO-1633)

BRO-1632 documented around the skills.sh footgun but didn't eliminate it: `npx skills add broomva/bstack` still reports "✓ Installed 1 skill" while landing **only** the root `SKILL.md` and dropping `bin/`, `scripts/`, `schemas/`, and templates (the repo-root-`SKILL.md` case of vercel-labs/skills#1523) — a deceptive success with **no working CLI**.

### Fixed

- **`SKILL.md` — self-warning banner.** The one file that survives the partial install now opens with a `[!CAUTION]` banner: if this file is all you have, your install is broken, here is the clone + `bstack bootstrap` fix (and the `--skill bstack` primer path for agents who only want the primitives). Converts the silent-deceptive install into a self-correcting one — the moment an agent loads the lone `SKILL.md`, it's told it's broken and how to fix it. (Relocating the root `SKILL.md` to a subdir was the alternative — rejected: it breaks in-repo `/bstack` loading and fails without telling the user what to do.)

### Added

- **`tests/skill-selfwarn-banner.test.sh`** — asserts the banner (marker + broken-install warning + clone-install fix command) stays near the top of `SKILL.md`.

### Notes

- Primitive count unchanged (**20**). `VERSION` 0.29.1 → 0.29.2. Full `tests/*.test.sh` green.

## 0.29.1 — 2026-07-01

### fix: fresh-VPS install — kill 404s from deleted repos, correct self-install, status workspace resolution (BRO-1632)

A fresh-VPS dogfood surfaced three breakages, all downstream of the BRO-1602 standalone-repo consolidation + bstack being treated as a skill.

### Fixed

- **`scripts/bootstrap.sh` — 404s on every fresh-host bootstrap.** The phase-1 skill install used a **hardcoded `SKILL_REPOS` map** pointing at ~18 standalone repos that no longer exist (`broomva/agentic-control-kernel`, `broomva/p9`, `broomva/persist`, `broomva/prompt-library`, `broomva/finance-substrate`, `broomva/deep-dive-research-skill`, …) — deleted in BRO-1602 — plus wrong entries (`content-creation`/`brand-icons` → `broomva/bstack`). Replaced the map + install loop with **delegation to `bin/bstack-skills install`** (roster-driven from `references/companion-skills.yaml`, inheriting the BRO-1588 `--skill <name> -g` fixes). The roster is now the single source of truth; there is no second skill→repo declaration to drift.
- **`README.md` — bstack half-installed via `npx skills add broomva/bstack`.** bstack is a **CLI + governance substrate** (root `SKILL.md` beside `bin/scripts/schemas/assets/`), so skills.sh hit the repo-root-`SKILL.md` case of [vercel-labs/skills#1523](https://github.com/vercel-labs/skills/issues/1523) and dropped everything but `SKILL.md`. Self-install is now documented as **`git clone` + `bstack bootstrap`**; the primitives *primer* is available separately as `npx skills add broomva/skills --skill bstack`.
- **`bstack status` — false blocking violations.** `bin/bstack-status` resolved the workspace as `${BROOMVA_WORKSPACE:-$PWD}` and never consulted the config `workspace:` key, so an unset env var + a cwd outside the workspace read the wrong `.control/` tree. New shared resolver `scripts/lib/resolve-workspace.sh` (`$BROOMVA_WORKSPACE` → `bstack-config get workspace` → `$PWD`); `bstack-status` resolves + **exports** `BROOMVA_WORKSPACE` so every collector it spawns inherits the correct root.
- **`bin/bstack-skills` — silent zero-install on a PyYAML-absent fresh host (found by P20 review — the exact BRO-1632 target scenario).** `parse_roster` required PyYAML; a fresh Ubuntu VPS has `python3` but not `python3-yaml`, so the import failed → 0 rows → `bstack bootstrap` reported success while installing **nothing**. Added a dependency-free awk fallback parser (byte-identical output on the roster) + a 0-row guard in `cmd_install` (fail loud when a non-empty roster parses to zero rows).
- **`scripts/revamp.sh` — a SECOND hardcoded map (found by P20 review).** `bstack revamp` (a shipped command) had its own `declare -A REPOS` over the same deleted repos → 404'd every invocation. Delegated to `bstack-skills install --all`.
- **Dead install references swept** — `scripts/doctor.sh`, `SKILL.md` (both the quick-start block and the bootstrap description), `references/primitives.md`, `references/quickstart.md`, `references/new-workspace-flow.md`, `RELEASE.md`, `scripts/postinstall.sh`, and the **README "Stack layers" table** (every `https://skills.sh/broomva/<deleted>` link 404'd) → all now point at the monorepo `--skill <name>` form or the clone-install. Stale skill counts (31/30/27) corrected.
- **`resolve-workspace.sh`** — added a `$PWD`-is-a-workspace tier (a cwd carrying `.control/policy.yaml` wins over the config default, so `cd other-ws && bstack status` reports the workspace you're in) and made `bstack-status` source the lib **fail-soft** (falls back to inline resolution instead of aborting under `set -e` if the lib is absent).

### Added

- **`tests/bootstrap-roster-source.test.sh`** — install-mechanism drift guard across **all** installer scripts (bin/ + scripts/): no literal standalone-repo install, no variable-indirected `npx skills add "$repo"` loop (the pattern the maps fed), no hardcoded `declare -A` skill→repo map, and both `bootstrap.sh` + `revamp.sh` delegate to `bstack-skills`. (The first version only scanned bootstrap.sh with a literal-match grep — it would have missed the revamp.sh map + variable indirection the P20 review caught.)
- **`tests/resolve-workspace.test.sh`** — 4-tier resolution (env → cwd-is-workspace → config → PWD).

### Notes

- Primitive count unchanged (**20**). Install-correctness fixes. `VERSION` 0.29.0 → 0.29.1. Full `tests/*.test.sh`: 27/27. **P20 cross-model review (3 lenses) ran on the first cut and found the PyYAML silent-no-op, the revamp.sh second map, an inadequate drift guard, and 6 more dead-ref surfaces — all fixed in this same version.** bstack stays a standalone product (not folded into broomva/skills — a CLI isn't skill-shaped); companion primer skill ships separately in the monorepo.

## 0.29.0 — 2026-06-29

### feat: Tier-2 `permissions:` + `trust_tiers:` policy schema — path-based capability model, never-auto-granted set, signed grants approval flow (BRO-1600)

Lands the schema half of the indirect-prompt-injection defense: a declarative capability layer in `assets/templates/policy.yaml.template` (template internal version `1.0` → `1.1`) that makes an agent's authority over the filesystem an explicit, reviewable surface instead of an implicit consequence of which tools are wired. Schema-first by design — the runtime hooks that enforce these blocks are sequenced follow-ups, matching the precedent set by `write_gate` (declared before its checker shipped).

### Added

- **`permissions:` block (path-based capability model).** Declares per-path-glob capabilities (read / write / execute) so authority is granted by location, not inherited globally. A `never_auto_granted:` set names capabilities that an agent can **never** self-grant in-loop (the dangerous-by-default surface — credential paths, governance files, the grant ledger itself); acquiring them requires the explicit approval flow below, never an in-session decision.
- **`trust_tiers:` block (T0–T4).** Five named trust tiers that scope what a given actor/context is permitted to do, from untrusted input (T0) up to operator-authorized (T4). Capabilities and paths bind to a minimum tier; requests below tier are refused.
- **Signed-grant approval flow (`grants.jsonl`).** An append-only, signed grant ledger: escalations to a `never_auto_granted` capability are recorded as signed grant entries, so every elevation is attributable and auditable after the fact rather than silently assumed.
- **`tests/policy-template-schema.test.sh`** — schema guard: asserts the template carries internal version `1.1` and that the `permissions:`, `never_auto_granted:`, `trust_tiers:` (T0–T4), and `grants.jsonl` flow are all present and well-formed, so the schema can't silently regress.
- **`references/security-primitives.md`** — documents the capability model, the T0–T4 tiers, the never-auto-granted set, and the signed-grant flow; cross-links `specs/2026-05-15-indirect-prompt-injection-defense.md §5`.

### Notes

- **Schema-first, enforcement-sequenced.** This ships the declarative contract only; the PreToolUse runtime hooks that enforce `permissions:` / `trust_tiers:` are the sequenced follow-ups per `specs/2026-05-15-indirect-prompt-injection-defense.md §5` — the same land-schema-then-wire-checker order `write_gate` used.
- Primitive count unchanged (**20**). This is a policy-schema addition, not a new P-row.
- `VERSION` 0.28.1 → 0.29.0 (minor: additive schema feature, backward-compatible).

## 0.28.1 — 2026-06-28

### fix: `bstack-skills install` lands every skill, in the dir `status` reads (BRO-1588)

Caught by a clean-room end-to-end dogfood (P11) of the merged skills-monorepo setup: every guard test and the mocked install test passed, but the **real** `bstack-skills install` only installs the FIRST roster skill, then silently stops (`Installed: 1`). A second, compounding defect: even that one skill lands where `status` can't see it.

### Fixed

- **`bin/bstack-skills` `cmd_install` — stdin drain (the truncation).** The loop reads the roster via `done < <(parse_roster)`, so the loop body's stdin **is** that pipe. The per-skill `$NPX_CMD …` call had no stdin redirect, so the real `npx skills add` subprocess drained the remaining roster rows off the pipe and the enclosing `read` hit EOF after skill #1. Fix: `… </dev/null >/dev/null 2>&1`. Empirically: exact pre-fix code installs 1/13 required; with `</dev/null`, 13/13. Pre-existing — predates the BRO-1584 `--skill` change; any stdin-reading subprocess in that loop drains it.
- **`bin/bstack-skills` `cmd_install` — global-install landing (the mismatch).** Production `add_args` had no `-g`, so the skills CLI installed **cwd-relative** (`./.agents/skills`), while `status` only checks `~/.agents/skills` + `~/.claude/skills` → an install↔status mismatch. Fix: append `-g`. Verified `-g` lands in the global `~/.agents/skills` (plus the per-agent `~/.claude/skills` when that agent's home dir is present at install time), so `status` reports `installed`; and it exits 0 even when exotic agents (Eve/PromptScript) reject global install. (Caveat: if `~/.claude` does not yet exist at install time the skill lands only in `~/.agents/skills`; `bstack skills install` is normally run from inside a Claude Code session where `~/.claude` exists, so the per-agent entry is created.)
- **`bin/bstack-skills` `cmd_install` — interactive prompt (latent, same root cause).** The `--interactive` `read -r -p … reply` read roster rows as the y/N answer; now reads from `</dev/tty`.

### Added

- **`tests/skills-install-no-stdin-drain.test.sh`** — regression guard: mocks `NPX_CMD` with a subprocess that **drains stdin** (like the real CLI) and asserts every roster skill is attempted (count == N, not 1). The existing `skills-install-uses-skill-flag.test.sh` mock does not read stdin, so it could not catch this — proven red (buggy) → green (fixed).
- **`tests/skills-install-uses-skill-flag.test.sh`** — added a `-g` assertion (every `broomva/skills` install carries `-g`, so it lands status-visible).

### Notes

- Primitive count unchanged (**20**). Installer correctness fix, not a new P-row.
- `VERSION` 0.28.0 → 0.28.1.

## 0.28.0 — 2026-06-11

### feat: Pattern H — non-code dogfood (knowledge-vault) + detection (BRO-1482)

Surfaced by dogfooding bstack into a non-code repo (a research vault): the full governance + control plane install language-agnostically and the P2 gate fires, but the dogfood cookbook had **no non-code entry** (only tauri/nextjs/expo/rust/rest/mcp/trading), so detection fell through to "Pattern Z — Unknown" and the agent had to author the validation predicate from scratch.

### Added

- **`references/dogfood-patterns.md` — Pattern H: Knowledge vault / Document repo (NON-CODE).** The dogfood pattern for repos with no build/test suite (research vaults, Obsidian graphs, ADR/decisions folders, spec libraries, manuscripts, contract repos). Ships a reference predicate (`vault-check.py` — required frontmatter + every `[[wikilink]]` resolves, wired as `make check`; the non-code analog of a test suite, `h ⟂ U`), a five-tier predicate menu (schema / cross-reference / checklist / rubric-judge / human-sign-off), the stack=knowledge-vault Dogfood Plan, and gotchas (well-formed ≠ correct; keep the predicate independent of the authoring agent).
- **Detection branch (`scripts/doctor.sh §13` + `scripts/onboard.sh`):** a markdown-dominant repo with no code build manifest (`entities/`/`.obsidian/`/`vault/` dir or ≥5 `.md` files) → `knowledge-vault`. Added a correct `CODE_MANIFEST` flag (a per-file loop — `ls a b c` returns non-zero if ANY one is missing, so it can't answer "are they all absent"). Checked **last before the Pattern Z fallback** so every code pattern gets first refusal; `no_code_manifest` keeps it from firing on a real codebase.
- Detection-algorithm pseudocode + the inline detection summary in the cookbook updated to include Pattern H.

### Notes

- Primitive count unchanged (**20**). This widens the P11 cookbook + detection, not a new P-row.
- Validation: dogfooded on a real non-code repo (research vault → `knowledge-vault`; vault-check RED→GREEN) and confirmed a manifest-less code repo does not misfire. Provenance: the live non-code dogfood (bootstrap landed identically, P2 gate blocked force-push/secret exit 2).
- `VERSION` 0.27.1 → 0.28.0.

## 0.27.1 — 2026-06-08

### fix: L3 rate gate counts mutations, not creations — unblocks the initial bootstrap commit (BRO-1435)

Found via live dogfooding (P11) of the v0.27.0 autonomous-loop demo: `bstack bootstrap` activates the L3 rate gate, then the user's very first `git commit` of the freshly-*scaffolded* governance is blocked — the gate counted the 5 newly-**created** L3 files as 5 L3 mutations (`5/1 EXCEEDED`). Creation is not mutation: there is no prior governance state to destabilize.

### Fixed

- **`scripts/l3-rate-gate.sh` — staged count:** a staged L3 path counts as a mutation only if it already exists at `HEAD` (`git cat-file -e HEAD:<path>`). Newly-created L3 files (and the first-ever commit, where `HEAD` is absent) are exempt.
- **`scripts/l3-rate-gate.sh` — committed count:** uses `git log --diff-filter=M` so commits that *added* L3 files (e.g. the bootstrap scaffold) don't consume the per-window budget; only commits that *modified* them do. Also switched the counter from `wc -l` on a `format:` stream to `grep -c .`, fixing a latent off-by-one (a single committed L3 mutation previously counted as 0).
- The pre-commit template calls the script (no duplicated logic), so this fixes both `bstack bootstrap` Day-1 UX and every deployed `.githooks/pre-commit`.

### Added

- **`tests/l3-rate-gate.test.sh`** — 4 hermetic cases: (A) creating 5 L3 files is exempt, (B) 1 modification is within budget, (C) a 2nd modification in the same window is blocked, (D) non-governance changes are ignored. 4/4 pass.

### Notes

- The gate's actual purpose is preserved: governance *modifications* are still rate-limited to one per `τ_a₃` window (verified by case C). Only *creation* is exempt.
- Primitive count unchanged (**20**). `VERSION` 0.27.0 → 0.27.1.

## 0.27.0 — 2026-06-08

### fix: ship + deploy the dangling P1/P2/P6/P7 hook scripts; scaffold METALAYER + schemas; document the two-flow bootstrap (BRO-1431)

Surfaced by building a from-scratch RCS/RSI template (rcs-template) as a gap-discovery probe for bstack's own bootstrap. Found a real safety bug plus two scaffold omissions, and the absence of a generative flow.

### Fixed

- **Dangling hook scripts (safety bug).** `settings.json.snippet` wired the P1 (conversation-bridge), P2 (control-gate), P6 (knowledge-catalog-refresh), and P7 (skill-freshness) hooks at `${BROOMVA_WORKSPACE}/scripts/*.sh`, but bstack shipped none of those scripts and bootstrap never copied them. Result: every workspace bootstrapped anywhere but the bstack origin had a **non-functional control gate (P2)** — the safety shield silently no-op'd because Claude Code invoked a script that did not exist. `doctor §7` detected the gap but nothing closed it. Now bstack **ships** all four (`scripts/{control-gate,skill-freshness,conversation-bridge,knowledge-catalog-refresh}-hook.sh`, self-contained + `$CLAUDE_PROJECT_DIR`-portable) and **deploys** them into `$WORKSPACE/scripts/` — `bootstrap` Phase 3.1 and `repair`'s `deploy_workspace_hooks` (idempotent, never overwrites). Dogfood proof: on a fresh workspace with no bstack on PATH, the deployed control-gate blocks `git push --force` (exit 2) and allows `git status` (exit 0).

### Added

- **`bootstrap` Phase 2 now scaffolds `METALAYER.md` + `schemas/{state,action,trace,evaluator,egri-event}.schema.json`** (the control-systems manifest + typed interfaces). Templates added under `assets/templates/` + `assets/templates/schemas/`. Previously only CLAUDE/AGENTS/policy/arcs scaffolded; the manifest and typed contract were omitted.
- **Two-flow bootstrap doc (SKILL.md).** Names and sequences the **structured flow** (deterministic scaffold — the lossless floor, no LLM) → **generative flow** (agent-authored, workspace-tailored setup — bespoke, to-the-ceiling) → **verify** (`bstack doctor` gates both). Mirrors the P18 Audience Category-B-projection vs Category-C-generative split, applied to workspace setup. Invariant: never wire a hook whose script isn't deployed.

### Notes

- Primitive count unchanged (**20**). This is a bootstrap correctness + completeness fix, not a new P-row.
- Hook-resolution is now consistent for the workspace-resolved hooks (all four deployed into `$WORKSPACE/scripts/`, self-contained on a fresh clone); the L0/L1 audit hooks remain `$BSTACK_REPO`-referenced (already resolving).
- `VERSION` 0.26.0 → 0.27.0.

## 0.26.0 — 2026-06-05

### feat: `bstack skills audit --require-tests` — skill-script test gate (BRO-1411 slice 2)

Adds a sixth audit report and a CI-gateable correctness check. Origin: `/checkit` on Garry Tan's "skillify" essay surfaced that bstack's `skills audit` covers *hygiene* (budget / duplicate / reachability) but never *correctness* of the skill layer. This is skillify step 3 ("unit tests on the deterministic code"), built bstack-native — the correctness counterpart to the existing five hygiene reports.

### Added

- **`scripts/skill-audit.py` report 6 — "Untested deterministic code".** Flags any skill that ships deterministic code (`scripts/*.{py,sh,mjs,js,ts}` or root-level) but no test file (`test_*.py`, `*_test.py`, `*.test.*`, `test_*.sh`). Markdown-only skills are exempt (nothing to test); test files themselves don't count as code. Always shown (informational); `--json` gains an `untested` array.
- **`--require-tests` flag** — escalates the report to a hard gate: exit 1 if any skill ships untested code. Default (no flag) stays exit 0, so the report informs without breaking existing callers; CI opts into enforcement.
- **`tests/skill-audit.test.sh`** — 4 new hermetic cases (T10–T13): untested detection (code-no-tests flagged, code+tests and md-only exempt), gate exit-1 under `--require-tests`, informational exit-0 without it, human-report section presence. 14/14 pass.

### Notes

- First real run over `~/broomva/skills`: **19 skills ship deterministic code with no tests** (the bstack analog of GBrain's "6/40 dark skills" finding). Informational today; backlog candidates for test backfill.
- Primitive count unchanged (**20**). Widens the `bstack skills audit` surface — not a new P-row. The `bstack-engine` "Skill-QA discipline" ledger row (workspace KG) tracks promotion eligibility.
- `VERSION` 0.25.0 → 0.26.0.

## 0.25.0 — 2026-06-05

### feat: doctor advisory + repair backfill for the Development Philosophy section (BRO-1409)

Follow-up to 0.24.0 (BRO-1406). The scaffold's idempotent-never-overwrite policy means newly-templated *content* never reaches existing workspaces — so the Development Philosophy section shipped only to new installs. This closes that gap for the section: `bstack doctor` surfaces it and `bstack repair` backfills it.

### Changed

- **`scripts/doctor.sh`** — new §4b advisory: if `AGENTS.md` lacks `## Development Philosophy`, print an `[info]` nudge to run `bstack repair`. Informational only — a pre-0.24.0 workspace legitimately lacks it; it is **not** a GAP and does **not** fail `--strict` (mirrors the §12 Pillars / §13 dogfood convention).
- **`scripts/repair.sh`** — new `backfill_philosophy_section()`: extracts the section verbatim from the template (heading → `## Bstack Core Automation Primitives` anchor, exclusive) via files only (no shell interpolation of content), and inserts it before the target's own anchor line in both `AGENTS.md` and `CLAUDE.md`. Runs before the "fully bstack-compliant" early-exit (same pattern as the hook merge), since the advisory is not a GAP. Idempotent (skips if present) and non-destructive (insert-only; skips with a warning if the anchor is absent). Honors `--dry-run` / `--apply-all`.
- **`tests/philosophy-backfill.test.sh`** — new: backfill + position + content-integrity + idempotency + `--dry-run` + missing-anchor + doctor-advisory (13 assertions).
- **`references/new-workspace-flow.md`** — documents §4b + the repair backfill.

### Notes

- Primitive count unchanged (**20**). Governance-substrate tooling, not a P-row.
- Backfill targets *content* gaps the never-overwrite scaffold skips — a general pattern (the hook merge does the same for `.claude/settings.json`).
- `VERSION` 0.24.0 → 0.25.0.

## 0.24.0 — 2026-06-05

### feat: scaffold a Development Philosophy section into AGENTS.md/CLAUDE.md on install (BRO-1406)

`bstack bootstrap` now scaffolds a **Development Philosophy** section into a new workspace's `AGENTS.md` (full section) and `CLAUDE.md` (anchor). It states four guiding principles — Think Before Coding · Simplicity First · Surgical Changes · Goal-Driven Execution — and backs each with the primitive(s) that hold it: Think→P14+P15, Simplicity→P20, Surgical→P14+P20, Goal-Driven→P11+P19, with a note that enforcement strength varies (P14/P15 are hard predicates; P20 is a judgment gate). Previously the scaffold deployed the primitive contract without this stated intent.

### Changed

- **`assets/templates/AGENTS.md.template`** — new `## Development Philosophy` section between Self-Meta Definition and the primitives table (so the *why* frames the *how*): 4-principle → backing-primitive table, the binding Ritual-vs-Substance rule, and an explicit invitation to extend it with project-specific principles.
- **`assets/templates/CLAUDE.md.template`** — short philosophy anchor after Identity, linking to `AGENTS.md#development-philosophy`.
- **`references/new-workspace-flow.md`** — deployed-files table note updated to describe the philosophy section.

### Notes

- **No code change** in `scripts/bootstrap.sh` — Phase 2 (`scaffold_governance_file`) copies whatever the templates hold. Idempotent-never-overwrite: **new** installs get the section automatically; existing workspaces are unaffected (backfill is the deferred `bstack doctor`/`repair` next step).
- **Not a new primitive.** Primitive count stays **20**. This is governance-substrate content, not a P-row — respects the L3 stability budget (λ₃≈0.006).
- Companion KG artifact (workspace repo, not this repo): `research/entities/tool/karpathy-claude-md-guidelines.md` documents the lineage + the principle→primitive mapping.
- `VERSION` 0.23.2 → 0.24.0.
- **Deferred:** (1) a `bstack doctor` check that lints for the section (makes it contract-enforced + lets `repair` backfill existing workspaces); (2) dogfood into bstack's own root governance + `~/broomva`.

## 0.23.2 — 2026-06-04

### docs: README sync to current contract + bench surfaced + P11 cross-reference (BRO-1376)

Closes a documentation-reconciliation gap surfaced by a post-ship audit of BRO-1205 (bench MVP) + BRO-1211 (Databricks live mode). The canonical surfaces (SKILL.md, `references/provider-standards.md`, CHANGELOG, spec, KG research entities) were already current; the public `README.md` was frozen at the P11 era and violated the CLAUDE.md Self-Documenting Standards rule #3 (counts must match SKILL.md as the authoritative source). `bstack doctor` does not lint the README, so the rot was not CI-enforced.

- **CHANGED** `README.md` — synced to the current contract:
  - "Eleven irreducible primitives" → **twenty**; primitive table extended P1–P11 → full **P1–P20** (wording from SKILL.md's enforcement table).
  - "28 curated skills" → **30** (matches SKILL.md authoritative count) across intro, Stack-layers header, and bootstrap description.
  - Commands section: was six (bootstrap/doctor/repair/status/validate/revamp); now also documents **`bench`**, `wave`, `crystallize`, `metrics`, `skills` under an "Orchestration & observability" subsection. `bench` links to `references/provider-standards.md`.
  - Reasoning-enforced primitive set corrected (P6, P9–P20) vs mechanism-enforced (P1, P2, P4, P5, P7, P8); closing narrative "eleven" → "twenty".
- **CHANGED** `references/primitives.md` — P11 Empirical Feedback Loop section now lists `bstack bench` as the dedicated P11 *measurement* substrate (table row + paragraph), cross-referencing `provider-standards.md` and the bench spec.
- **NOTE** Out of scope (separate audit): the deeper skill-count reconciliation (SKILL.md says 30 curated; `companion-skills.yaml` lists 65 full roster incl. optional). README follows SKILL.md per rule #1.

No code, no behavior change. Companion KG artifact (workspace repo, not this repo): `research/entities/pattern/openai-compatible-provider-abstraction.md` documents the provider-abstraction architecture that BRO-1211 introduced.

## 0.23.1 — 2026-06-01

### docs: P6 reflex tightening — "a reflex, not a request, **and never a question**" (BRO-1288)

Closes the **permission-to-document anti-pattern**: agents asking *"do you want me to create an entry / file this into the knowledge graph?"* instead of capturing autonomously.

The P6 reflex already said *"a reflex, not a request"* but every statement framed it as *run the `bookkeeping run` pipeline unprompted* — about the pipeline **invocation**, never the **capture act**. So an agent could honor "not a request" (didn't wait to be told to run the pipeline) while still gating *creation of the artifact* behind a user yes/no. Adds the third clause — **"and never a question"** — closing the interrogative leak.

Statement-tightening of P6, **not** a new primitive (same failure-mode class; respects the L3 stability budget λ₃≈0.006; mirrors the 2026-05-29 PR-comment-resolution decision). **Primitive count stays 20.**

### Changed

- **`references/primitives.md`** — P6 Reflexive Trigger Rule: opening tightened to *"a reflex, not a request, and never a question"*; new trigger #4 (file discrete graph-worthy items proactively); a **"Never a question"** paragraph naming the permission-to-document anti-pattern. Capture stays bounded by the Nous gate (proactive ≠ indiscriminate).
- **`assets/templates/AGENTS.md.template`** — same P6 reflex tightening, so the rule propagates into every workspace `bstack` bootstraps.
- **`assets/templates/CLAUDE.md.template`** — P6 primitive-table invariant cell now states the proactive-capture rule.

### Notes

- No CLI/behavior change; documentation/governance only. Canary unaffected.
- `VERSION` 0.23.0 → 0.23.1.
- Workspace-side surfaces (`CLAUDE.md` §Ritual-vs-Substance, `AGENTS.md`, entity `pattern/proactive-documentation.md`, bstack-engine ledger) ship in the workspace repo PR for BRO-1288.

## 0.23.0 — 2026-05-29

### fix+feat: gitignore-aware, public-repo-aware, non-destructive bootstrap (issue #67)

Found dogfooding v0.22.0 on existing real repos (a downstream workspace, broomva.tech): bootstrap is built for *fresh* workspaces and did two unsafe things + lacked one needed capability on repos with their own hooks/CI/gitignore.

### Fixed

- **`install-l3-stability.sh` no longer clobbers a TRACKED `.githooks/pre-commit`.** On a repo with a committed pre-commit (e.g. broomva.tech's multimedia-asset validator), bootstrap overwrote it with the bstack L3 rate-gate hook — moving the original to `.pre-commit.local` — **even when `core.hooksPath` ≠ `.githooks`**, so the bstack hook never even fired. Now: if the hook is git-tracked, **skip + warn** (the committed hook is authoritative; `--force` still allows the move-aside). An *untracked* hook is still preserved as `.pre-commit.local` as before.

### Added

- **`bootstrap.sh` Phase 2.6 — gitignore reconciliation + public-repo advisory.** Reconciles `.gitignore` against the committable-vs-machine-local manifest:
  - machine-local telemetry (`.control/audit/*.jsonl`) → auto-added to `.gitignore` if missing.
  - committable substrate (`.control/arcs.yaml`, `rcs-parameters.toml`, `policy.yaml`) → **warns** if gitignored (a coverage gap — the loop won't survive a fresh clone), never auto-un-ignores (publishing a maybe-private file is the human's call).
  - **public-repo advisory** (via `gh repo view --json visibility`, graceful if absent): on a PUBLIC remote, surfaces that scaffolded governance is committable-and-public so the operator reviews for secrets before pushing.
- `tests/gitignore-aware-bootstrap.test.sh` — 5 assertions covering both fixes (tracked-hook preserved, untracked-hook sidecar still works, audit-glob added, committable-ignored warning). 5/5.

### Notes

- Additive + non-blocking: Phase 2.6 skips gracefully on a non-git workspace; canary 14/14 unaffected.
- The manual handling on a downstream workspace + broomva.tech (broomva.tech#211) is the spec this automates.
- `VERSION` 0.22.0 → 0.23.0.

## 0.22.0 — 2026-05-28

### feat: wire the RCS control loop on `bstack bootstrap` (close the split-brain)

`onboard.sh` (the wizard) wired the control loop via `install-rcs-stability.sh`; `bootstrap.sh` (the `/bstack bootstrap` command — what the SKILL.md tells agents to run) **never did**. Freshly-bootstrapped workspaces had governance files but an **open loop** — no L0/L1 audit hooks, no `.control/audit/`, no closure-arc definitions. And `doctor` reported all of that as soft `[info]`, so the loop being open was invisible.

This release makes `/bstack bootstrap` wire the loop, scaffold the loop definitions, and report loop liveness as a first-class verdict.

### Added

- **`bootstrap.sh` Phase 3.5 — RCS loop wiring.** Bootstrap now calls `install-rcs-stability.sh` (L0 PostToolUse + L1 Stop audit hooks + `.control/audit/` + L3 gates), reusing the same idempotent installer the wizard uses. Guarded by `BSTACK_SKIP_RCS=1` (mirrors `BSTACK_SKIP_SKILLS=1`) for governance-only bootstrap. The `|| true` guard preserves bootstrap's non-blocking contract under `set -e`.
- **`bootstrap.sh` Phase 2 — `.control/arcs.yaml` scaffold.** The closure-contract arcs (the workspace's own editable loop definitions) are now scaffolded from `arcs.yaml.template` alongside CLAUDE.md / AGENTS.md / policy.yaml. (`compute-arc-status.sh` already fell back to the bundled template; scaffolding gives the workspace an editable copy.)
- **`doctor.sh` §23 — Control-loop closure verdict.** The single verdict answering "is the loop wired + connected + running?" — three states: (a) substrate absent, (b) wired-but-idle, (c) wired + running + closing. Composes W (audit hooks + dir) / R (audit logs fresh < 7d) / C (arcs + composite-ω resolvable). The W check reads **both** `settings.json` and `settings.local.json` — Claude Code merges them at runtime, and shared repos legitimately keep machine-local hook paths in the gitignored `settings.local.json` (surfaced by dogfooding on a downstream repo, whose tracked `settings.json` uses repo-relative vendored hooks). **Soft by default** (audit logs are empty until the first hook fires; a hard default would redden every fresh bootstrap for purely temporal reasons); `BSTACK_LOOP_STRICT=1` promotes "wired-but-idle" to a hard `--strict` gap for CI lanes. §19 already hard-gates the case that matters (a wired loop genuinely diverging), so §23 doesn't double-count it.

### Changed

- `tests/canary/01-fresh-bootstrap.test.sh` — now asserts `PostToolUse` hook, `.control/audit/`, `.control/arcs.yaml`, and the L0/L1 audit markers (covers Phase 3.5 + arcs scaffold). 14/14.
- `references/new-workspace-flow.md` — documents that `bootstrap` (not only `onboard`) wires the loop; adds arcs.yaml + §20–§23 to the doctor-report summary.
- `VERSION` 0.21.10 → 0.22.0.

### Notes

- Idempotent + additive: re-running bootstrap (or bootstrap after onboard, in either order) is a no-op — hook markers (P1/P6/P2/P7/P17 vs L3-G0 vs L0-audit/L1-audit) are all distinct; `scaffold_governance_file` early-returns `[keep]` on existing files.
- `doctor.sh` resolves `WORKSPACE="${BROOMVA_WORKSPACE:-$HOME/broomva}"` — running it from a sub-repo without `BROOMVA_WORKSPACE` set measures the parent workspace, not `$PWD`. (Surfacing this as a possible future UX fix; out of scope here.)

## 0.21.10 — 2026-05-27

### revert: --full-depth no longer needed after broomva/skills restructure

Companion to [broomva/skills PR #11](https://github.com/broomva/skills/pull/11) (merge `ab2d05b`), which removed the root `SKILL.md` from `broomva/skills` to align with the [`anthropics/skills`](https://github.com/anthropics/skills) ecosystem-canonical monorepo shape (best practice per [`agentskills.io`](https://agentskills.io/specification)).

With the root `SKILL.md` gone, the `npx skills` CLI's default search descends into `skills/<name>/` automatically — `--full-depth` is no longer required.

### Reverted

- `references/skills-roster.md` — dropped `--full-depth` from 26 `--skill` install commands
- `scripts/skill-graduate.sh` — dropped `--full-depth` from the 4 generated install commands (commit msg, monorepo PR body, redirect-stub README, stub PR body). Future graduations now emit the canonical command form.
- `VERSION` 0.21.9 → 0.21.10

### Net effect across the 0.21.x line

| Release | What it did |
|---|---|
| 0.21.9 | Added `--full-depth` as a workaround for the root-SKILL.md shadowing (post-dogfood) |
| 0.21.10 | Removed `--full-depth` after the broomva/skills restructure eliminated the root cause |

The roster's `npx skills add broomva/skills --skill <name>` commands are now both **correct AND minimal** — matching the form used by all other monorepos in the ecosystem.

20/20 tests (graduate + audit) still pass.

---


## 0.21.9 — 2026-05-26

### fix(install): `--skill` commands require `--full-depth` (dogfood finding)

`/dogfood` validation of the skills-monorepo install path found that `npx skills add broomva/skills --skill <name>` returns **"Found 1 skill"** (only the root catalog) — the `npx skills` CLI short-circuits subdirectory search once it finds a root `SKILL.md`. The monorepo's `skills/<name>/` subdirs are invisible without `--full-depth`.

Empirically verified 2026-05-26: without flag → "Found 1 skill"; with `--full-depth` → "Found 53 skills" + handoff/pre-mortem install correctly (files on disk, content confirmed).

**Fix:**
- `references/skills-roster.md` — all 26 `--skill` install commands now include `--full-depth`
- `scripts/skill-graduate.sh` — the 4 generated install commands (commit msg, monorepo PR body, redirect-stub README, stub PR body) now include `--full-depth`, so future graduations produce correct stubs
- `VERSION` 0.21.8 → 0.21.9

The command was asserted ~58× across the migration arc but never run until the dogfood. Classic P11: compile-time/spec-level correctness ≠ runtime correctness.

---


## 0.21.8 — 2026-05-26

### `bstack skills audit` — skill registry audit (Phase 6c)

New subcommand `bstack skills audit` — crystallizes the "Skill Registry Audit" pattern (bstack-engine candidate ledger, 3/3 instances: Steipete's skill-cleaner + the 2026-05-25 manual inventory + P7 Freshness as a degenerate single-dimension case). Adapts Steipete's skill-cleaner (steipete/agent-scripts) algorithm for Claude Code + bstack.

Five reports:
1. **Budget** — total description token cost (`ceil(utf8_bytes / chars_per_token)`, identical to Steipete) vs a ceiling (default 20,000 = 2% of 1M). Flags over-budget.
2. **Duplicates** — same skill name across >1 distinct realpath (symlink-deduped, so the `.agents` ↔ workspace symlink case doesn't false-positive).
3. **Registry coherence** — `companion-skills.yaml` vs installed roots: registered-but-missing + installed-but-unregistered.
4. **Unused** — no invocation trace in recent Claude Code session logs (`~/.claude/projects/**/*.jsonl`, replacing Codex's `~/.codex/history.jsonl`); `--months` window; `--no-logs` to skip.
5. **Roots** — skill count per root.

`--json` for machine output. Env-overridable (`BSTACK_AUDIT_ROOTS`, `BSTACK_DIR`, `BSTACK_AUDIT_LOG_GLOB`) for hermetic testing.

### First real-run findings (2026-05-26, against the 3 broomva skill roots)

- 362 skills, 331 unique names across `~/.claude/skills` + `~/.agents/skills` + `~/broomva/skills`
- Description budget at **223% of the 2% ceiling** (44,681 tokens / 20,000) — corroborates the 2026-05-25 skill-cleaner reading (269% over the broader Codex+plugin set)
- 31 cross-root duplicates (mostly snapshot-in-.claude + source-in-workspace — expected, but worth surfacing)

### Files

- **NEW** `scripts/skill-audit.py` (~250 lines) — the auditor; pyyaml-based; env-overridable for hermetic tests
- **NEW** `tests/skill-audit.test.sh` — 9 hermetic tests (fake roots + registry + logs; realpath-dedupe, duplicate detection, registry coherence, unused detection, budget flag). All pass.
- **CHANGED** `bin/bstack-skills` — `audit)` dispatch + usage
- **VERSION** `0.21.7` → `0.21.8`

This completes the skills-monorepo meta-tooling: `graduate` (migrate skills in) + `audit` (keep the registry healthy).

---


## 0.21.7 — 2026-05-26

### `bstack skills graduate` — crystallized Tier-2 migration (Phase 6b)

New subcommand `bstack skills graduate <name>` that automates the Tier-2 skill-graduation pattern which ran **8 times manually** on 2026-05-25/26 (Phases 2–4f: strategy bundle, content ×2, research+finance, specialty, neuroscience, orcahand dedup). This is the P16 crystallization of that pattern — rule-of-three exceeded ~8× over.

What it automates:
1. Clone source repo + monorepo into temp worktrees
2. Copy canonical content into `skills/<target>/` — excluding `.git`, dot-prefixed IDE-mirror dirs, `LICENSE`, `skills-lock.json` (the exact exclusion set learned across the 8 manual runs)
3. Append a row to the monorepo README Tier-2 table
4. Commit + push + open PR on the monorepo
5. `--stub` (default ON): add a redirect-stub README to the source repo + open PR
6. `--merge` (default OFF): merge the opened PRs
7. Cleanup temp clones (trap on EXIT)

Supports `--target` (rename, e.g. drop `-skill` suffix), `--source-repo`, `--monorepo`, `--category`, `--description`, `--exclude` (repeatable), `--dry-run`.

The registry update (companion-skills.yaml + skills-roster.md + VERSION + CHANGELOG) is intentionally NOT automated — it needs a coordinated bstack version bump a human/agent reviews. The script PRINTS the exact registry entry to add (copy-paste ready).

### Files

- **NEW** `scripts/skill-graduate.sh` — the graduation engine (~230 lines). Env-overridable `BSTACK_GRADUATE_GH` / `BSTACK_GRADUATE_GIT` / `BSTACK_GRADUATE_TMPDIR` / `BSTACK_GRADUATE_DRY_RUN` for hermetic testing.
- **NEW** `tests/skill-graduate.test.sh` — 9-test offline smoke (arg-parse, dry-run, rename detection, stub-gh/git execution path with copy + exclude verification, no-SKILL.md error). All 9 pass.
- **CHANGED** `bin/bstack-skills` — adds `graduate)` dispatch + usage entry.
- **CHANGED** `SKILL.md` + `bin/bstack` — advertise the subcommand.
- **VERSION** `0.21.6` → `0.21.7`.

### Provenance

The pattern's 8 manual instances are the audit trail (broomva/skills PRs #2–#9 + broomva/bstack PRs #53–#59). Crystallization closes the loop: the next graduation is `bstack skills graduate <name>` instead of a full manual clone→copy→README→PR→stub→registry cycle.

---


## 0.21.6 — 2026-05-26

### Phase 4f orcahand migration + dedup (final Tier-2 migration)

The last Tier-2 migration. `orcahand` consolidated to broomva/skills Tier-2 monorepo (broomva/skills PR #9 merge `df4fb13`), resolving the Phase-0 contested dedup case.

`broomva/orcahand` and `broomva/orcahand-skill` were true duplicates (both 180K, identical SKILL.md + assets/ + references/ + schemas/ + scripts/, both `name: orcahand`). Per user decision: migrate the canonical (`.agents`-symlinked) `broomva/orcahand` → `skills/orcahand/`; archive BOTH source repos with redirect-stubs.

### Source repos deprecated (both, 6mo window until 2026-11-26)

- broomva/orcahand PR #1 (merge `4e637ed`)
- broomva/orcahand-skill PR #1 (merge `f753966`)

### Files changed

- `references/companion-skills.yaml` — 1 NEW entry (orcahand); 63 → 64 total
- `VERSION` — `0.21.5` → `0.21.6`
- `CHANGELOG.md` — this entry

### Migration complete

**47 skills now in broomva/skills monorepo.** All Tier-2 candidates from the inventory doc are migrated, except `broomva/mirage` (no remote on GitHub — flagged as an anomaly, not actionable). The skills-monorepo migration arc (Phases 2–4f) is complete.

---


## 0.21.5 — 2026-05-26

### Phase 4e neuroscience migration (TRIBE v2 family)

3 standalone-repo neuroscience skills migrated to broomva/skills Tier-2 monorepo (broomva/skills PR #8 merge `ca7de88`):

- `tribe-v2-agent-alignment` — cortical alignment benchmarking for AI encoders
- `tribe-v2-bci-applied` — applied BCI + neuro-informed content optimization
- `tribe-v2-neuroscience` — in-silico fMRI prediction

All NEW registry entries (none were previously registered).

### Finding: `_shared/` is demand-driven

The strategy doc anticipated a `_shared/tribe-v2/` directory. On inspection, the 3 skills have DISJOINT reference sets (arcan-integration / cortical-region-atlas / brain-regions — no file overlap). No `_shared/` extraction warranted. This validates the principle: `_shared/<category>/` is created only when concrete shared content exists, never speculatively.

### Source repos deprecated (6mo window until 2026-11-26)

- broomva/tribe-v2-agent-alignment PR #1 (merge `7bca620`)
- broomva/tribe-v2-bci-applied PR #1 (merge `1e3ea14`)
- broomva/tribe-v2-neuroscience PR #1 (merge `64165b7`)

### Files changed

- `references/companion-skills.yaml` — 3 NEW entries (60 → 63 total)
- `VERSION` — `0.21.4` → `0.21.5`
- `CHANGELOG.md` — this entry

### Cumulative monorepo state: 46 skills

---


## 0.21.4 — 2026-05-26

### Phase 4d specialty domain migration (largest batch)

17 standalone-repo skills migrated to broomva/skills Tier-2 monorepo (broomva/skills PR #7 merge `1be5fd9`). 2 renamed during migration to drop `-skill` suffix per ecosystem norm.

By sub-category:

**Hardware, robotics, physical (6):** bitnet, capx-agentic-robotics, openrocket-sim, sdr-satellite, ocean-genomics, microgrid-agent

**Compute & remote infrastructure (4):** colab-remote, remote-gpu, claude-code-channels, claude-remote-sessions

**Audio, voice, media (2, both renamed):** omnivoice (from omnivoice-skill), livecoding

**Advisory & consulting (3, one renamed):** phronesis, procurer, alkosto-wait-optimizer (from alkosto-wait-optimizer-skill)

**Health & body (2):** health, founder-mode-oncology (Phase-0 contested case lean accepted)

### Source repos deprecated (17 redirect-stubs merged 2026-05-26)

bitnet · livecoding · openrocket-sim · sdr-satellite · capx-agentic-robotics · ocean-genomics · phronesis · procurer · alkosto-wait-optimizer-skill · omnivoice-skill · microgrid-agent · claude-code-channels · claude-remote-sessions · colab-remote · remote-gpu · health · founder-mode-oncology — all archived after 6mo deprecation (2026-11-26).

### Excluded from this batch

- `broomva/mirage` — repository does not exist on GitHub (anomaly flagged in inventory § 8)
- `broomva/orcahand` — Phase-0 contested dedup decision between `broomva/orcahand` (runtime) and `broomva/orcahand-skill` (duplicate); deferred to Phase 4f

### Files changed

- `references/companion-skills.yaml` — 16 NEW entries + 1 entry rewritten (alkosto-wait-optimizer)
- `references/skills-roster.md` — install commands updated
- `VERSION` — `0.21.3` → `0.21.4`
- `CHANGELOG.md` — this entry

### Total registry size

44 → 60 entries (+16 net)

### Cumulative monorepo state

43 skills under `broomva/skills/skills/`:
- 2 workflow & lifecycle
- 9 strategy & decision intelligence
- 9 content & media
- 3 research & intelligence
- 3 finance
- 6 hardware/robotics/physical
- 4 compute & remote
- 2 audio/voice/media
- 3 advisory/consulting
- 2 health & body

---


## 0.21.3 — 2026-05-25

### Phase 4c research + finance migration

Six more skills migrated from standalone `broomva/<name>` repos into `broomva/skills` Tier-2 monorepo (broomva/skills PR #6 merge `e2bdf14`). Three renamed during migration to drop the `-skill` suffix per ecosystem norm:

| Old repo | New monorepo path | Notes |
|---|---|---|
| `broomva/deep-dive-research-skill` | `skills/deep-dive-research-orchestrator/` | Renamed to match canonical skill name in registry |
| `broomva/social-intelligence` | `skills/social-intelligence/` | NEW registry entry |
| `broomva/harness-engineering-skill` | `skills/harness-engineering-playbook/` | Renamed; preserves `required: true` |
| `broomva/investment-management` | `skills/investment-management/` | NEW registry entry |
| `broomva/wealth-management` | `skills/wealth-management/` | NEW registry entry |
| `broomva/haima-skill` | `skills/haima/` | Renamed; runtime crate stays at `broomva/haima` (separate concern) |

### Source repos deprecated (6mo window until 2026-11-25)

- broomva/deep-dive-research-skill PR #1 (merge `c39a293`)
- broomva/social-intelligence PR #3 (merge `b0d2bc5`)
- broomva/harness-engineering (renamed from -skill at GitHub level) PR #1 (merge `55edcde`)
- broomva/investment-management PR #7 (merge `557a950`)
- broomva/wealth-management PR #1 (merge `5022c12`)
- broomva/haima-skill PR #2 (merge `c8f5014`)

### Files changed

- `references/companion-skills.yaml` — 4 NEW entries (social-intelligence, investment-management, wealth-management, haima) + 2 entries rewritten (deep-dive-research-orchestrator, harness-engineering-playbook) — total 40 → 44
- `references/skills-roster.md` — install commands updated
- `VERSION` — `0.21.2` → `0.21.3`
- `CHANGELOG.md` — this entry

### Cumulative monorepo state

26 skills under `broomva/skills/skills/`:
- 2 workflow & lifecycle (handoff, make-spec)
- 9 strategy & decision intelligence
- 9 content & media
- 3 research (deep-dive-research-orchestrator, social-intelligence, harness-engineering-playbook)
- 3 finance (investment-management, wealth-management, haima)

---


## 0.21.2 — 2026-05-25

### Phase 4b content & media migration (final content batch)

Six more standalone-repo skills migrated into the broomva/skills Tier-2 monorepo (broomva/skills PR #5 merge `e932c7b`). After this release, all 9 content/media skills identified in the strategy doc inventory are in the monorepo:

- `content-creation` — full-stack content pipeline; ships 45MB of demonstration campaigns (bstack-launch, open-source-stack). Registry entry updated to monorepo path.
- `content-engine` — **NEW** registry entry. AI content studio bundling 4 sub-skills (autopilot, cinema, dna, loop) under `skills/content-engine/skills/`.
- `launch-video` — **NEW** entry. Remotion-based Liquid Glass launch video.
- `ltx-video` — **NEW** entry. LTX-2.3 video generation (Lightricks 22B DiT model).
- `creative-review` — **NEW** entry. Meta creative review with style scoring.
- `brainrot-for-good` — **NEW** entry. Dopamine-aware video editing for valuable content.

### Source repos deprecated (6mo window until 2026-11-25)

- broomva/content-creation PR #5 (merge `88c7ff7`)
- broomva/content-engine PR #2 (merge `9761756`)
- broomva/launch-video PR #1 (merge `dfe48e6`)
- broomva/ltx-video PR #1 (merge `f8962ab`)
- broomva/creative-review PR #1 (merge `bcaea5a`)
- broomva/brainrot-for-good PR #1 (merge `7f22dd6`)

### Files changed

- `references/companion-skills.yaml` — 5 new entries + 1 entry rewritten; total 35 → 40 entries
- `references/skills-roster.md` — install commands updated for 6 entries
- `VERSION` — `0.21.1` → `0.21.2` (additive patch)
- `CHANGELOG.md` — this entry

### Monorepo state after this release

20 skills installed in `broomva/skills/skills/`:
- 2 workflow & lifecycle (handoff, make-spec)
- 9 strategy & decision intelligence
- 9 content & media (this release completes the content batch)

---


## 0.21.1 — 2026-05-25

### Phase 4a content & media migration

Three more skills migrated from standalone `broomva/<name>` repos into the `broomva/skills` Tier-2 monorepo (broomva/skills PR #4 merge `2f5aec4`):

- `blog-post` — full-stack blog post production (substantial: 28KB SKILL.md + examples/ + references/ + scripts/publish.sh + templates/). **NEW** registry entry (was previously bundled / not registered separately).
- `brand-icons` — brand icon and visual identity asset generation. Registry entry updated from `repo: broomva/brand-icons` → `repo: broomva/skills, skillPath: skills/brand-icons/SKILL.md`.
- `seo-llmeo` — SEO and LLM Engine Optimization (audits, meta tags, structured data, llms.txt). Registry entry updated to monorepo path.

Each source repo carries a redirect-stub README during a 6-month deprecation window (until 2026-11-25):
- broomva/blog-post PR #1 (merge `a7d90b6`)
- broomva/brand-icons PR #1 (merge `2e20534`)
- broomva/seo-llmeo PR #1 (merge `2b635d6`)

### Files changed

- `references/companion-skills.yaml` — 2 entries rewritten (`brand-icons`, `seo-llmeo`), 1 new entry added (`blog-post`)
- `references/skills-roster.md` — install commands updated to monorepo paths
- `VERSION` — `0.21.0` → `0.21.1` (additive patch — new entries + corrected install paths)
- `CHANGELOG.md` — this entry

### Pattern note: multi-source-repo migration

Phase 3 migrated 9 sub-skills from ONE bundled source (`broomva/strategy-skills/.skills/`). Phase 4a tests the multi-source pattern — 3 separate standalone source repos, each with full skill layout (`SKILL.md` + scripts/ + references/ + assets/). The migration command is now well-rehearsed and ready to crystallize into the `bstack skill graduate` CLI (Phase 6b).

`broomva/blog-post`'s root canonical content was preserved; 24 IDE-specific dotfile-mirror dirs (`.agent/`, `.claude/`, `.continue/`, etc.) were excluded as deployment artifacts — downstream agents resolve to `skills/blog-post/SKILL.md` per the agentskills.io spec.

---

## 0.21.0 — 2026-05-25

### Schema additive bump — `skillPath` field for monorepo support

`schemas/companion-skills.v1.json` gains an optional `skillPath` field on each skill entry. When a skill lives inside a monorepo (e.g. `broomva/skills`), `skillPath` is the relative path to its `SKILL.md` within that repo, e.g. `skills/<name>/SKILL.md`. Combined with `repo`, install becomes `npx skills add <repo> --skill <name>`. The field is **purely additive** — existing entries that omit it continue to work as standalone per-skill installs. Schema version remains 1 (no breaking change).

### Strategy & decision-intelligence migration (Phase 3 of skills-packaging strategy)

Per [`broomva/workspace docs/specs/2026-05-25-skills-packaging-strategy.html`](https://github.com/broomva/workspace/blob/main/docs/specs/2026-05-25-skills-packaging-strategy.html) §8 Phase 3, the 9 strategy sub-skills migrated from the bundled `broomva/strategy-skills` repo (where they lived under `.skills/<name>/SKILL.md`) into the `broomva/skills` Tier-2 monorepo at `skills/<name>/SKILL.md`. The registry entries previously pointed at per-skill `broomva/<name>` repos that never existed as standalones (stale-registry condition). This release fixes the install paths.

Migrated entries (now using monorepo `skillPath`):

- `pre-mortem` — 4-category failure-mode analysis + mitigation plan
- `premortem` — Klein/Kahneman premortem with parallel sub-agent deep-dives (NEW — was missing from registry)
- `braindump` — raw thoughts → Obsidian with auto-categorization
- `morning-briefing` — daily brief from vault priorities + action items
- `drift-check` — priority drift report (stated vs actual effort)
- `strategy-critique` — red-team critique of strategy documents
- `stakeholder-update` — multi-audience generator (technical / business / customer)
- `decision-log` — structured decision capture → vault
- `weekly-review` — weekly vault change scan + attention flags

Install paths:
```bash
# New (per-skill from monorepo)
npx skills add broomva/skills --skill pre-mortem
npx skills add broomva/skills --skill braindump
# ... etc

# Backward-compat (bundled install via deprecated repo, 6mo window until 2026-11-25)
npx skills add broomva/strategy-skills
```

Related: `broomva/skills` PR #3 (merge `af42d83`); `broomva/strategy-skills` redirect-stub PR #1.

### Workflow & lifecycle skills registered

The two Tier-2 prototypes that graduated in `broomva/skills` PR #2 (merge `f21515e`) — `handoff` and `make-spec` — are now in the registry. Both `min_bstack_version: 0.21.0` (need `skillPath` field added by this release).

- `handoff` — fresh-session handoff doc drafting (workflow & lifecycle category)
- `make-spec` — native-HTML design-doc scaffold per P18 Category-C (design category)

### Files changed

- `schemas/companion-skills.v1.json` — adds optional `skillPath` field with pattern validation
- `references/companion-skills.yaml` — replaces 8 strategy entries with 9 monorepo entries; adds `handoff` + `make-spec`; total entries +3 net (was 32, now 35)
- `VERSION` — `0.20.0` → `0.21.0`
- `CHANGELOG.md` — this entry

### Migration notes for downstream consumers

- Workspaces with `companion-skills.yaml` `schema_version: 1` continue to validate — `skillPath` is additive.
- The 8 old strategy entries pointed at `repo: broomva/<name>` repos that never existed; downstream `bstack doctor` runs that tried to resolve those installs would have errored. After this release, those installs resolve via the monorepo path.
- `min_bstack_version: 0.21.0` is set on every new/changed entry to signal that the consumer's `bstack` must be `≥ 0.21.0` to recognize `skillPath`.

---

## 0.20.0 — 2026-05-22

### Cross-review CLI — restore the P20 mechanism (BRO-1227 Fix B)

The P20 (`broomva/cross-review`) primitive — cross-model adversarial review on substantive PRs before merge — failed reliably during the 2026-05-21 Wave 3 dispatch session: both Cato sub-agent dispatches stalled within 6-7 tool uses with path-resolution errors. The Cato agent was invoked from the miami workspace but asked to read files at `~/broomva/broomva.tech/...` — the working tree was on a different branch than the PR's head SHA, so `Read`-tool calls drifted into "let me locate the actual repo" loops and never produced output.

This release ships **Fix B**: a `bstack cross-review` CLI that reads PR contents via `gh pr diff` + `gh api repos/.../contents/<path>?ref=<sha>`. Working-tree state is eliminated as a variable — the CLI can be invoked from any cwd; only `--repo <owner/name>` + PR number matter.

### New files (3)

- **NEW** `scripts/cross-review.py` — argparse CLI. Fetches PR metadata (`gh pr view`), the diff (`gh pr diff`), and post-change file contents (`gh api …/contents/<path>?ref=<head_sha>`); skips lock files and >2000-line adds; bundles into a structured codex prompt; invokes `codex exec --sandbox read-only --model gpt-5.4 --skip-git-repo-check` with a 240s default timeout; parses JSON verdict (with fallback `try_parse_json` extractor that recovers a balanced `{…}` object from prose-wrapped output); writes structured JSON to `.bstack-cross-review/<pr>.json` + markdown to `<pr>.md`. Verdict schema: `verdict` (pass/concerns/fail/skipped) × `anti_slop_score` (0-10) × `criticality` (high/medium/low) × `findings[]` × `blind_spots_surfaced[]` × `summary`. Optional `--post-comment` posts the markdown verdict back to the PR. Exit codes: 0 pass · 10 concerns · 20 fail · 30 skipped · 2 invocation/gh failure.
- **NEW** `bin/bstack-cross-review` — thin shim mirroring `bin/bstack-wave`: dispatches to `scripts/cross-review.py`, forwards argv unchanged.
- **NEW** `tests/cross-review.test.sh` — 8-test hermetic offline smoke (dispatcher routing, argparse rejection cases, module import, `try_parse_json` recovery from prose-wrapped JSON, `exit_code_for_verdict` mapping). No network calls — end-to-end validation is the per-PR `--dry-run` against real PRs documented in the PR body.

### Changed files (3)

- **CHANGED** `bin/bstack` — adds `cross-review)` dispatch entry routing to `bin/bstack-cross-review`. Adds usage section "Review" with a one-liner pointing at `cross-review <pr-num> --repo <owner/name>` (`≥ 0.20.0`). Adds the canonical invocation to the Examples block.
- **CHANGED** `SKILL.md` — Quick start block lists `bstack cross-review` with the BRO-1227 Fix B annotation and 0.20.0 introduction marker.
- **CHANGED** `VERSION` — `0.19.0 → 0.20.0`.

### Why Fix B over Fix A or Fix C

- **Fix A** (add `--cwd` parameter to Cato dispatch) leaves the working-tree-state coupling intact — every future P20 invocation has to remember to set it, and a stale checkout silently degrades review quality. The failure mode comes back the next time someone uses Cato across repos.
- **Fix B** (always read from git, never the working tree) eliminates the failure mode by construction. The bug surface goes away.
- **Fix C** (full skill repo + agent definition + tmp-checkout pipeline) is the *complete* answer but requires writing the `~/.claude/skills/cross-review/` skill, deciding whether the Cato agent stays as the codex-exec frontend or gets re-architected, and managing the tmp-checkout cleanup contract. Larger blast radius — deferred to a follow-up once Fix B has soaked.

### Test plan executed

```
bash -n bin/bstack-cross-review                                      # syntax OK
bash -n bin/bstack                                                   # syntax OK
python3 -m py_compile scripts/cross-review.py                        # OK
bin/bstack --help | grep cross-review                                # 2 lines
bin/bstack cross-review --help | head -20                            # argparse usage
bin/bstack cross-review 195 --repo broomva/broomva.tech --dry-run    # 9 files fetched, 1 lock skipped
bash tests/cross-review.test.sh                                      # 8/8 pass
```

### What's next (not in this release)

- Apply `bstack cross-review` to the 3 PRs that merged WITHOUT P20 cross-review last session — broomva.tech#195, #196, life#1427 — and post retro-verdicts as PR comments. Out of scope for this PR (no code change needed; this PR ships the tool).
- File a follow-up for the full `~/.claude/skills/cross-review/` skill (Fix C scope) once Fix B has soaked through ≥3 P20 invocations.

### Backreferences

- BRO-1227 — P20 cross-review mechanism gap (closes via Fix B)
- 2026-05-22 session handoff — `/Users/broomva/conductor/archived-contexts/broomva/wave-3-dispatch-and-linear-updates/handoffs/2026-05-22-SESSION-HANDOFF.md` §"Queued + ready to dispatch"
- CLAUDE.md §"Cross-Review (P20)" — the discipline rule this mechanism enforces

## 0.19.0 — 2026-05-22

### Closure Contract — generalize 5-tuple from 4 RCS layers to N declared arcs

Builds on **v0.18.0** (Phase 8 federation, BRO-47) — the federation registry is the substrate that lets per-workspace arc declarations roll up via `bstack status --aggregate`. Together, v0.18.0 + v0.19.0 close the substrate-completion arc through the user-defined-arcs layer.

v0.14.0 + v0.16.0 already shipped a 5-tuple `(plant, sensor, controller, actuator, termination)` for **4 hard-coded RCS layers** via `assets/templates/rcs-parameters.toml.template` + `scripts/compute-budget-status.sh`. This release lifts the same pattern from those 4 layers to **N user-declared domain arcs** the workspace actually runs every day (PR greenflow, bookkeeping promotion quality, deploy reliability, etc.).

The closure contract: every arc declares `(id, plant_surfaces, sensor, actuator, termination, tau_a, shield_ref)`. The agent's reasoning is the universal Π (controller) — that's not declared, it's the default binding when `actuator.kind == "agent_reasoning"`. Script / mcp_tool / http actuators bind specific mechanisms while keeping the agent in the supervisory role.

Companion: point-in-time → trend monitoring for composite-ω. `compute-budget-status.sh --trend` appends one snapshot per call to `.control/audit/composite-omega-history.jsonl`, then reads the last 7 days and reports slope + verdict (`stable_flat | drift_up | drift_down | volatile`). Doctor §21 surfaces a hard gap only on `drift_down` — composite stability shrinking is the signal worth interrupting on.

### New files (4)

- **NEW** `schemas/arcs.v1.json` — JSON-schema draft-07 for `.control/arcs.yaml`. Mirrors the style of `schemas/policy.v1.json` and `schemas/workspaces.v1.json`. Required arc fields: `id` (same character class as workspace registry name), `plant_surfaces` (free-form URIs), `sensor` (enum: `exit_code | json_path | log_match | metric_threshold`), `actuator` (enum: `agent_reasoning | script | mcp_tool | http`), `termination` (enum: `predicate | wallclock | score_threshold | exit_zero`), `tau_a` (number, seconds). Optional: `shield_ref` pointing at a `policy.yaml` gate.
- **NEW** `assets/templates/arcs.yaml.template` — declarative arcs template with 2 worked examples and heavy commentary mirroring the rcs-parameters.toml.template intro cadence. Example 1: `code-pr-greenflow` (json_path sensor, agent_reasoning actuator, predicate termination, tau_a=1800s). Example 2: `bookkeeping-promotion-quality` (exit_code sensor, agent_reasoning actuator, score_threshold termination, tau_a=86400s).
- **NEW** `scripts/compute-arc-status.sh` — per-arc verdict reader; mirrors the shape of `scripts/compute-budget-status.sh` exactly. Looks at `.control/arcs.yaml` → falls back to bundled template. For each arc: runs the sensor (`bash -c` for exit_code/json_path/metric_threshold; regex against log file for log_match), reads most recent termination event from `.control/audit/arc-<id>.jsonl`, evaluates termination predicate, emits verdict `green | yellow | red | unknown`. Outputs JSON (default) or `--human` table. Exit codes: 0 all green, 1 ≥1 red, 2 config missing, 3 python3 unavailable. Ships its own inline minimal YAML parser (modeled on `scripts/workspace.py` `_yaml_minimal_parse`) — PyYAML preferred, falls back when absent, both code paths exercised by the test suite.
- **NEW** `tests/arcs-validation.test.sh` + **NEW** `tests/omega-drift-trend.test.sh` — hermetic bash test suites in the `tests/metrics-pipeline.test.sh` style. 6 + 6 tests; both GREEN under system Python (PyYAML, no tomllib path) AND homebrew Python (tomllib, no PyYAML path). Tests exercise schema rejection (`schema_version: 99`), template loading, override precedence, drift_down / drift_up / stable_flat verdicts on synthetic data, and idempotent history-line writes per `--trend` call.

### Changed files (2)

- **CHANGED** `scripts/compute-budget-status.sh` — adds `--trend` flag. Without `--trend`: existing point-in-time behavior preserved. With `--trend`: appends `{ts, omega, per_layer}` snapshot to `.control/audit/composite-omega-history.jsonl`, then reads last 7 days, computes least-squares slope, baseline (median of first day in window), deviation, volatility (CV), and verdict. Verdict heuristic prefers drift detection over volatility when there's a clear directional signal (slope sign matches relative-deviation sign with magnitude > 1%); volatility is the residual category. Trend block surfaces in `--human` as one extra line and as a top-level `trend` object in `--json`.
- **CHANGED** `scripts/doctor.sh` — adds §20 and §21. §20 reads `.control/arcs.yaml` (informational when absent), reports arc count + completeness count, surfaces last-termination-event timestamp per arc; hard gap only if `schema_version != 1`. §21 reads `composite-omega-history.jsonl`, calls `compute-budget-status.sh --trend --json`, reports last/baseline/slope/verdict; hard gap only if `verdict == drift_down`.

### Test plan executed

```
bash -n scripts/compute-arc-status.sh                            # syntax OK
bash -n scripts/compute-budget-status.sh                         # syntax OK
bash -n scripts/doctor.sh                                        # syntax OK
python3 -c "import json; json.loads(open('schemas/arcs.v1.json').read())"  # schema parses
bash scripts/compute-arc-status.sh --human                       # reads template, prints table for both arcs
bash scripts/compute-budget-status.sh --trend --human            # writes 1 history line, prints trend line
bash tests/arcs-validation.test.sh                               # 6/6 GREEN under both python envs
bash tests/omega-drift-trend.test.sh                             # 6/6 GREEN
bash scripts/doctor.sh against ~/broomva                         # §20 + §21 visible; 87/89 (2 pre-existing gaps unrelated)
```

### Honest scope caveats

- The minimal inline YAML parser inside `compute-arc-status.sh` covers exactly the shape `schemas/arcs.v1.json` declares. Workspaces that hand-write `.control/arcs.yaml` with PyYAML-only features (anchors, multi-doc, flow-style) will need PyYAML installed; otherwise stick to the block-scalar shape shown in the template.
- `arc-<id>.jsonl` audit-event writers are not shipped in this PR. Termination events are *read* by `compute-arc-status.sh` when present; for now, only `wallclock` and `exit_zero` terminations evaluate without a prior recorded event. `predicate` and `score_threshold` arcs surface `yellow` (running) until an event lands. Follow-up: add `scripts/arc-event-hook.sh` so actuators can record verdicts as they close.
- Verdict thresholds in `--trend` (1% relative deviation, 10% coefficient of variation) are heuristic and calibrated for the broomva workspace's λ range. Tighten / loosen via follow-up policy.yaml block after rule-of-three failure modes accumulate.
- The "ω is shrinking" signal in §21 fires only after ≥ 2 history points span the 7-day window. Workspaces that don't periodically invoke `--trend` (no scheduled call from `/loop` or a cron) will see only `stable_flat` regardless of underlying drift.

### Spec doc + cross-references

- Anchored arcs: prior PR (v0.16.0) shipped the 4-layer hard-coded analogue (`assets/templates/rcs-parameters.toml.template`); v0.14.0 shipped the L3 enforcement; this PR generalizes both surfaces to N user-declared arcs.
- Why not a new primitive: the Closure Contract is the *generalization* of the existing (X, U, h, Π, T) substrate that L0–L3 already use. It's a declarative surface lift, not a new reflex. **P21 "Closure Contract" promotion candidate logged** — promotion to a numbered primitive deferred until rule-of-three concrete failures are recorded (per the L3 stability budget's stability budget for governance churn). The candidate ledger lives in `research/entities/pattern/bstack-engine.md` per CLAUDE.md §Bstack Engine.

---
## 0.18.0 — 2026-05-22

### Phase 8 — Multi-workspace federation registry

Closes the substrate-completion-arc Phase 8 backlog item: introduces an opt-in
host-level registry (`~/.broomva/global/registry.yaml`) that catalogues every
bstack-governed workspace on this machine, plus a `bstack status --aggregate`
rollup that walks the registry and surfaces cross-workspace composite-ω.
Federation is **read-only aggregation** — each workspace remains the source
of truth for its own state; the registry is the index, not the database.

This release lands on top of v0.16.0 (multi-layer RCS closure) and v0.17.0
(BROOMVA_ROOT convention). Together they form the substrate that PR2
(v0.19.0, BRO-48 — Closure Contract) generalizes from 4 hard-coded RCS layers
to N user-declared domain arcs.

### New scripts + bin (3)

- **NEW** `bin/bstack-workspace` — 90-line bash dispatcher delegating to
  `scripts/workspace.py`. Subcommands `register | list | info | deregister`
  with `--json` + `--tag` + per-subcommand `--path`/`--name` filters. Exit
  codes documented in the help block: 0 ok, 2 invalid args, 3 schema/parse
  error, 4 target not found, 5 name conflict at different path.
- **NEW** `scripts/workspace.py` — 523-line Python registry manager with an
  inline minimal-YAML parser fallback (when PyYAML is absent), atomic
  writes (`.tmp` + `replace`), and schema-version checking. Honors
  `BSTACK_REGISTRY` env (default `~/.broomva/global/registry.yaml`) and
  `BSTACK_DIR` for VERSION detection. SLO: register/list p50 < 100ms.
- **NEW** `schemas/workspaces.v1.json` — JSON-schema draft-07 contract for
  the registry. `schema_version: 1` is the only valid value at v0.18.0;
  field `bstack_version` matches `^[0-9]+\.[0-9]+\.[0-9]+(-[A-Za-z0-9.-]+)?$`;
  `name` matches `^[A-Za-z0-9][A-Za-z0-9._-]*$` (1–64 chars).

### New tests (1)

- **NEW** `tests/workspace.test.sh` — 203-line hermetic bash suite, 10 cases:
  fresh register, refresh on same path, name conflict at different path (exit
  5), `info --path` reports `registered: true`, deregister by path, deregister
  miss (exit 4), schema_version=99 → exit 3, tag accumulation on refresh,
  invalid name (exit 2), `--help` block renders. Every test uses
  `BSTACK_REGISTRY=$(mktemp)` so the host registry is untouched. All 10 GREEN.

### Changed (4)

- **CHANGED** `bin/bstack` — dispatcher: new `workspace) exec
  "$BIN_DIR/bstack-workspace" "$@"` case + `Federation:` usage section
  + `status --aggregate` cross-reference under Observability.
- **CHANGED** `bin/bstack-status` — adds `--aggregate` (alias
  `--multi-workspace`) flag. Reads the registry via `bash bin/bstack-workspace
  list --json`, then for each entry attempts `bash <path>/bstack/scripts/compute-budget-status.sh --json`
  (falls back to reading `<path>/.control/audit/composite-omega.jsonl`),
  emits a table: name × bstack_version × composite_ω × last_seen × verdict.
  JSON form via `--json --aggregate`. Read-only, no writes anywhere.
- **CHANGED** `scripts/doctor.sh` — adds §20 (Workspace federation registry):
  informational when no registry present (federation opt-in); hard gap on
  schema mismatch (`schema_version != 1`); soft warning on entries with
  `last_seen_at > 30 days`. Reads `BSTACK_REGISTRY` env or default path.
- **CHANGED** `assets/templates/{SKILL,AGENTS,CLAUDE}.md.template` — light
  surface updates so freshly-bootstrapped workspaces document the
  `bstack workspace` commands. Federation is **not a new primitive** (no
  P21); it composes existing primitives (Snapshot P15 + multi-layer ω
  from v0.16.0 §19).

### Doctor section table after this release

| § | Title | Source | Hard gap when |
|---|---|---|---|
| §14 | RCS stability budget | compute-lambda.sh | any λᵢ ≤ 0 |
| §15 | L3 stability gate-flow wiring | install-l3-stability.sh | (informational only) |
| §16 | L0 plant audit | l0-tools.jsonl | >10000 events runaway |
| §17 | L1 autonomic reflex compliance | l1-reflexes.jsonl | compliance < 30% |
| §18 | L2 EGRI promotion throttle | l2-promotions.jsonl | over τ_a₂ budget |
| §19 | Multi-layer composite health | compute-budget-status.sh | any layer unstable |
| §20 | Workspace federation registry | bin/bstack-workspace list | schema_version != 1 |

### Test plan executed

- `bash -n` syntax check across all new + modified scripts → clean.
- `bash bin/bstack-workspace --help` → renders subcommand block.
- `BSTACK_REGISTRY=/tmp/test.yaml bash bin/bstack-workspace register --path /tmp --name test --json`
  → exit 0, action: registered.
- `BSTACK_REGISTRY=/tmp/test.yaml bash bin/bstack-workspace list --json` → count: 1.
- `BSTACK_REGISTRY=/tmp/test.yaml bash bin/bstack-workspace deregister --name test --json`
  → exit 0, count: 0.
- `bash tests/workspace.test.sh` → 10/10 GREEN.
- `bash scripts/doctor.sh` against worktree → 87/90 passed (baseline; §20
  fires as informational with no registry — same total).
- `bash scripts/compute-budget-status.sh --human` against ~/broomva
  → composite still stable.

### Honest scope caveats

- Federation is **local-filesystem only**. No network/IPC transport. A
  workspace on a remote host has to register itself locally; cross-host
  rollup is deferred.
- The registry is **read-only aggregation**. `bstack status --aggregate` does
  not mutate any registered workspace's state. CRDT-replicated cross-workspace
  promotion (the swarm-autoresearch-loop primitive) is a future Phase 8.5
  spec, not in this release.
- `last_seen_at` is updated on `register` (which is also "refresh"); it is
  not automatically updated by `--aggregate`. A future hook may bump
  `last_seen_at` on every successful `compute-budget-status.sh` invocation
  per workspace.

### Spec doc + cross-references

- Linear ticket: BRO-47
- Prior release: v0.17.0 (BROOMVA_ROOT convention, #47, BRO-1223 follow-up)
- Next release: v0.19.0 (Closure Contract — arcs.yaml + composite-ω drift trend,
  BRO-48) builds on this substrate.
- Concept entity: `research/entities/concept/closure-contract.md` (in broomva
  workspace) — captures the 5-tuple generalization Phase 8 helps enable.

## 0.17.0 — 2026-05-22

### Crystallize `BROOMVA_ROOT` env-var convention (BRO-1223 follow-up)

Adds `references/conventions.md` — a new home for cross-cutting workspace conventions (the things every script should follow but no single primitive owns). First entry: **C1 — `BROOMVA_ROOT` env-var as the workspace-root override**, with rule-of-three earned across 6 callsites in 3 repos (broomva/kg, broomva/bookkeeping, broomva/workspace).

The convention prevents the failure mode surfaced by the haystack benchmark suite (BRO-1223): scripts that hardcode `~/broomva` silently overwrote the live workspace when invoked with non-standard layouts (e.g., isolated `/tmp/` fixtures). Documented patterns for Python + bash; documented `BROOMVA_WORKSPACE` (used by `bstack doctor`) as a historical synonym treated as semantically equivalent.

- **NEW** `references/conventions.md` — first cross-cutting workspace convention reference. Includes a candidate ledger for 4 additional patterns observed once during this session (LLM-as-index architecture, auto-compact catalog, haystack benchmark pattern, defensive post-conversion bounds check) — all awaiting rule-of-three before promotion.
- **CHANGED** `VERSION` — `0.16.0` → `0.17.0`. Additive minor bump — no behavior change, new reference doc.

### Why a new file (not extending an existing one)

`references/primitives.md` defines primitive contracts; `dogfood-patterns.md` defines per-stack validation patterns; `stack-architecture.md` describes the architectural composition. None is the right home for cross-cutting workspace conventions that span all primitives. A dedicated file keeps each reference doc's scope clean.

### Candidate ledger philosophy

The ledger at the bottom of `references/conventions.md` mirrors the workspace-side `research/entities/pattern/bstack-engine.md` candidate ledger — but listed here for bstack agents who don't have the workspace substrate available. The 4 listed candidates (LLM-as-index, auto-compact, haystack pattern, defensive bounds check) all derive from BRO-1223 work but are single-instance today; promotion to a full convention entry awaits 2 more recurrences each. Per the P16 Crystallize discipline: ≥3 instances + concrete mechanism + stated invariant + stated failure mode.

### Refs

BRO-1223 follow-up.

## 0.16.0 — 2026-05-22

### Multi-layer RCS closure — extending the control loop across L0/L1/L2

Closes the gap identified in PR #45 review: v0.14.0 wired *enforcement* only at L3 (governance), while **L0/L1/L2 had no audit, no per-layer doctor sections, no programmatic feedback into the control loop**. The receipts produced by `broomva/dogfood` were human-read artifacts but did not feed back into the multi-layer stability budget.

This release adds per-layer sensors, audit logs, doctor sections, and a composite multi-layer health report. The dogfood receipt and every tool call become the empirical sensors that calibrate the RCS hierarchy.

### New scripts (5)

- **NEW** `scripts/l0-tool-audit-hook.sh` — Claude Code PostToolUse hook. Logs every tool call (tool name, latency_ms, is_error, file_path when applicable) as one JSONL line to `.control/audit/l0-tools.jsonl`. Always exits 0; never blocks.

- **NEW** `scripts/l1-reflex-audit-hook.sh` — Claude Code Stop hook. Scans the session transcript for evidence of 21 /autonomous reflexes firing (mechanism cube, lens intake, snapshot, dep-chain, worktree decision, ticket, dogfood plan, validation, first write, empirical, PR opened, watcher, healing, cross-review, deploy verify, receipt, PR comments, auto-merge, cleanup, bridge, bookkeeping). Writes per-session compliance bitmask + anti-rationalization-line evaluation to `.control/audit/l1-reflexes.jsonl`.

- **NEW** `scripts/l2-promotion-audit-hook.sh` — L2 (EGRI / Crystallize P16) candidate-promotion sensor. Called by `bookkeeping.py promote` step with promotion metadata. Counts promotions in last τ_a₂ window (1h default); enforces budget (5 promotions/window default). Exit 2 with warning when over budget — caller SHOULD defer remaining promotions.

- **NEW** `scripts/compute-budget-status.sh` — Multi-layer health reader. Reads all four audit logs (.control/audit/l[0-3]-*.jsonl) + parameters.toml; computes per-layer observed metrics in each layer's τ_a window; emits composite verdict (stable / stable_warn / unstable) per layer + overall.

- **NEW** `scripts/install-rcs-stability.sh` — Unified multi-layer installer. Delegates L3 setup to install-l3-stability.sh (preserves v0.14.0 behavior), then merges PostToolUse (L0) + Stop (L1) hook entries into `.claude/settings.json` via `_bstack_primitive` markers. Creates `.control/audit/` directory. Idempotent.

### New template (1)

- **NEW** `assets/templates/settings.json.multi-layer-hooks.snippet` — PostToolUse + Stop hook entries. Composes additively with v0.14.0's `settings.json.l3-stability-hook.snippet` (PreToolUse) — each hook entry is uniquely identified by `_bstack_primitive` marker (`L0-audit`, `L1-audit`, `L3-G0`) so re-installation is structurally idempotent.

### Doctor extensions (4 new sections)

- **CHANGED** `scripts/doctor.sh` adds:
  - **§16 L0 plant audit** — tool-call count + latency mean + error count over last 10min (informational; hard gap only on >10000 events runaway).
  - **§17 L1 autonomic reflex compliance** — per-session mean compliance rate over last 24h + dogfood-yes count (hard gap if < 30%; soft warn 30-60%).
  - **§18 L2 EGRI promotion throttle** — promotions in last τ_a₂ window vs budget; hard gap when over budget.
  - **§19 Multi-layer composite health** — calls compute-budget-status; surfaces per-layer verdicts (`L0=stable L1=stable L2=stable L3=stable` form). Hard gap only if any layer "unstable".

### Onboard + repair (wired to install-rcs-stability)

- **CHANGED** `scripts/onboard.sh` calls `install-rcs-stability.sh` after bootstrap (replaces v0.14.0 call to `install-l3-stability.sh`). Falls back to L3-only installer if multi-layer one is absent.
- **CHANGED** `scripts/repair.sh` runs `install-rcs-stability.sh` when doctor reports any L0/L1 audit-log gap, missing G0/G1/G2, or unstable λ. Falls back to L3-only installer.

### What changes operationally

Before v0.16.0:
- L0/L1/L2 stability was uncontrolled at the audit level.
- The dogfood receipt was a PR artifact, not a control-loop sensor.

After v0.16.0:
- Every tool call logs to L0 audit. Every session ends with an L1 reflex-compliance record. Every bookkeeping promotion records to L2.
- `bstack doctor §19` and `bash scripts/compute-budget-status.sh --human` show the multi-layer health on demand.
- The dogfood receipt's anti-rationalization line is parsed by the L1 Stop hook and recorded as a binary signal — receipts auto-feed back into the control loop.

### The 4-gate flow now per-layer

| Layer | Sensor | Audit log | Doctor section | Throttle |
|---|---|---|---|---|
| L0 plant | PostToolUse hook | `l0-tools.jsonl` | §16 | informational; runaway detection |
| L1 autonomic | Stop hook (transcript scanner) | `l1-reflexes.jsonl` | §17 | hard gap if compliance < 30% |
| L2 EGRI | bookkeeping promote step | `l2-promotions.jsonl` | §18 | hard gap if over τ_a₂ budget |
| L3 governance | PreToolUse + git pre-commit + GH Actions (v0.14.0) | `l3-edits.jsonl` | §14 + §15 | hard gap if λ₃ ≤ 0 |

### Test plan executed

- `bash -n scripts/*.sh` — syntax clean on all new + modified scripts
- `compute-budget-status.sh --human` against ~/broomva → reports L0=stable L1=stable L2=stable L3=stable; composite ω = 0.006398
- L0 hook tested with synthetic JSON input → entry appended correctly to l0-tools.jsonl
- L2 hook tested with `--slug --type --score --source` → entry appended; over-budget case (5 + 1 in 1h) → exit 2 with warning
- `install-rcs-stability.sh --dry-run` on fresh workspace → reports all install steps without writing
- `install-rcs-stability.sh` real → L3 (4 files via install-l3-stability) + L0 + L1 hooks merged into settings.json + .control/audit/ created
- Re-run installer → all hooks skipped via `_bstack_primitive` markers (idempotent)
- doctor.sh against ~/broomva → §16-§18 informational (audit logs not yet wired in broomva); §19 reports L0=stable L1=stable L2=stable L3=stable composite. 89/91 passed, 2 pre-existing gaps unrelated.

### Honest scope caveats

- L0 audit-log retention is unbounded by default; rotation policy (`policy.yaml [audit_retention]`) is deferred to a follow-up.
- L2 wiring requires `bookkeeping.py promote` to call `l2-promotion-audit-hook.sh`. The hook itself ships in this PR; the bookkeeping integration is a small follow-up in the broomva/bookkeeping repo (one-line subprocess.run after the promotion write).
- L1 transcript-scanner uses heuristic substring matches against the session log. False positives possible (e.g., "interceptor" in a non-validation context counts as r10_empirical). The heuristic is intentionally permissive at v0.16.0; tightening is a follow-up after rule-of-three failure cases accumulate in the audit log.

### Spec doc + cross-references

- Spec: `~/broomva/conductor/workspaces/broomva/doha/docs/reports/2026-05-22-multi-layer-closure-spec.html`
- Prior PR (L3 closure): broomva/bstack#45 (v0.14.0, merged 2026-05-22)
- Dogfood skill: github.com/broomva/dogfood v0.1.0
- /autonomous flow record: `~/broomva/conductor/workspaces/broomva/doha/docs/reports/2026-05-22-autonomous-flow-achieved.html`

---

## 0.15.0 — 2026-05-22

### Add `broomva/kg` to managed-skill registry + catalog policy reader (BRO-1223 follow-up)

Promotes the LLM-as-index `/kg load` skill from workspace-local v1 (shipped in 0.12.0 at `~/.claude/skills/kg/`) to a managed bstack companion skill. This closes the **Future work** item explicitly anchored in the 0.12.0 CHANGELOG: *"Promote `broomva/kg` to its own GitHub repo + bstack skills-lock entry once usage exceeds rule-of-three (≥3 sessions with load-bearing `/kg load` invocations)."*

The skill is what makes the LLM-as-index architecture (BRO-1223) ergonomic in agent sessions: tier-1 (catalog-only, ~5ms) routes via `docs/knowledge-index.md` for the common case; tier-2 (body-grep fallback, ~300ms) auto-fires when tier-1 returns fewer than N matches, recovering topics whose vocabulary lives in entity prose but not the dense catalog. Empirical receipts from rule-of-three: peak per-query context drops from 29% → 4.6% of 1M (6.3× reduction); cumulative session tokens 23.8× fewer over 10 queries.

- **CHANGED** `references/companion-skills.yaml` — adds `kg` as a `required: true` knowledge-category skill under primitive **P6**, placed alongside `knowledge-graph-memory` (its sibling in the P6 family).
- **CHANGED** `scripts/doctor.sh` §7 — the `/kg load` check now (a) accepts either a managed install (`~/.claude/skills/kg/` OR `~/.agents/skills/kg/`) or a legacy workspace-local v1 install, and (b) the gap message points at `npx skills add broomva/kg`.
- **CHANGED** `references/skills-roster.md` — adds `kg` as row #6 in **Memory & Consciousness**, between `knowledge-graph-memory` and `prompt-library`. Header count 27 → 28.
- **CHANGED** `VERSION` — `0.14.0` → `0.15.0`. Minor bump because this adds a new **required** managed skill.

### `scripts/doctor.sh` §7 catalog stale threshold now reads from `.control/policy.yaml` (closes BRO-1223 I1)

§7 catalog freshness check previously hardcoded `48h`. Three components used three different "stale" values across the workspace (kg.py: 24h, doctor.sh: 48h, hook: 5-min cooldown) — BRO-1223 P20 flagged this as I1.

- **CHANGED** `scripts/doctor.sh` §7 — `_stale_h` sourced from `.control/policy.yaml` `catalog.stale_doctor_hours` (single source of truth), falling back to 48h when policy.yaml is absent/malformed/PyYAML-missing. Active threshold reported in OK message.
- **P20 round-1 defensive coding**: argv-passed key/default via `sys.argv` (avoids `SyntaxError` on single-quote-in-path); regex-validated output (`[[ "$_raw" =~ ^[0-9]+$ ]]`) — empty/non-numeric stdout falls back cleanly.

Pairs with `broomva/workspace` PR (adds the `catalog:` block to `.control/policy.yaml` + rewires `kg.py` + `knowledge-catalog-refresh-hook.sh` to read from it via the same pattern). All three consumers now sit behind a single source of truth. Also pairs with `broomva/kg` v0.2.0 push (BROOMVA_ROOT env var + `_load_catalog_policy()` at the skill source — closes the P20 C2 self-regression vector).

### Cross-repo composition

- **`broomva/kg`** — live at https://github.com/broomva/kg, now at v0.2.0 (MIT-licensed; ships `SKILL.md`, `scripts/kg.py` with BROOMVA_ROOT env var + policy.yaml reader, `README.md`, `LICENSE`). Pushed BEFORE this PR merges to prevent the self-regression vector flagged by P20.
- **`broomva/workspace`** — adds the `catalog:` policy block + env-var overrides in `kg.py` mirror + `bench-kg.py`.
- **`broomva/bookkeeping`** — adds `BROOMVA_ROOT`/`KG_PY` env-var lookup in the tier-2 regression test.

### Why P6, not a new primitive

`kg` operationalizes P6 (Bookkeeping) at the **load** end of the loop — the dual of `knowledge-graph-memory` (which captures conversation logs into the knowledge graph). Same primitive, opposite arrow. No L3 stability-budget impact because no new P-N row.

---

## 0.14.0 — 2026-05-22

### L3 stability closure — compute + enforce λ in every bstack workspace

Closes the gap between the RCS paper (`research/rcs/papers/p0-foundations/`) and operational reality. Previously, `λ₃ ≈ 0.006` was cited in CLAUDE.md and AGENTS.md as static text — no bstack script or hook computed or enforced it. This release wires the math + a four-gate flow (Claude Code hook → git pre-commit → CI → doctor) so every bstack-using workspace inherits computational stability checking on first onboard.

### New scripts

- **NEW** `scripts/compute-lambda.sh` — bash CLI that recomputes per-level λᵢ from a workspace's `parameters.toml` (looks at `.control/rcs-parameters.toml`, `research/rcs/data/parameters.toml`, or the bundled template). Implements the formula `λᵢ = γᵢ − L_θᵢ·ρᵢ − L_dᵢ·ηᵢ − βᵢ·τ̄ᵢ − ln(νᵢ)/τ_aᵢ`. Emits JSON or human-readable; exit 0 if all stable, 1 if any λᵢ ≤ 0, 3 on drift > 1e-4 (`--strict`).

- **NEW** `scripts/l3-rate-gate.sh` — governance commit rate limiter. Reads L3-class path patterns from `.control/rcs-parameters.toml` `[gates.l3_paths]` (default: CLAUDE.md, AGENTS.md, .control/policy.yaml, .control/rcs-parameters.toml, METALAYER.md). Counts L3-class commits in the last τ_a₃ window (default 86400s = 1 day). Exits 0 within budget, 1 exceeded. Supports `--staged` (include uncommitted-but-staged for pre-commit use) and `--warn-only`.

- **NEW** `scripts/install-l3-stability.sh` — one-shot installer that deploys the L3 gate flow into a workspace: `.control/rcs-parameters.toml` + `.githooks/pre-commit` (G1) + `.github/workflows/l3-stability.yml` (G2) + `.claude/settings.json` PreToolUse hook entry (G0). Idempotent; existing files preserved unless `--force`. Settings.json merge is structurally idempotent (skips if `_bstack_primitive: "L3-G0"` already present).

- **NEW** `scripts/l3-stability-pretool-hook.sh` — Claude Code PreToolUse hook backend. Receives tool-call JSON on stdin; emits warning + audit-log entry when an Edit/Write/MultiEdit targets an L3 path. Defaults to `approve` (informational) — never blocks the agent; emits a `reason` string Claude Code surfaces into context.

### New templates

- **NEW** `assets/templates/rcs-parameters.toml.template` — default workspace parameters (L0–L3 calibrated from `research/rcs/data/parameters.toml`). Includes `[derived.lambda]` cached values + `[gates.l3_paths]` patterns. Self-documenting with the formula and customization notes for non-Life runtimes.

- **NEW** `assets/templates/githook-pre-commit-l3-rate.sh.template` — Gate G1 git pre-commit hook. Calls `l3-rate-gate.sh --staged`; blocks commit if rate exceeded (override with `git commit --no-verify`). Chains to existing `.githooks/pre-commit.local` if user had a hook before bstack onboarded.

- **NEW** `assets/templates/gh-workflow-l3-stability.yml.template` — Gate G2 GitHub Actions workflow. Triggers on PRs touching L3 paths; runs `compute-lambda.sh` + `l3-rate-gate.sh`; comments on the PR with the per-level λ + composite ω + rate verdict; status check `stability-check` fails if any λᵢ ≤ 0 (can be made required via branch protection).

- **NEW** `assets/templates/settings.json.l3-stability-hook.snippet` — Gate G0 Claude Code PreToolUse hook entry. Merged into `.claude/settings.json` by `install-l3-stability.sh`. Fires on Edit/Write/MultiEdit; backend is `scripts/l3-stability-pretool-hook.sh`.

### Doctor extensions

- **CHANGED** `scripts/doctor.sh` adds two sections:
  - **§14 RCS stability budget** — calls `compute-lambda.sh`; reports composite ω; HARD gap if any λᵢ ≤ 0; SOFT gap on drift > 1e-4 under `--strict`.
  - **§15 L3 stability gate-flow wiring** — verifies G0 (settings.json hook), G1 (.githooks/pre-commit), G2 (.github/workflows/l3-stability.yml), and rcs-parameters.toml are present in the workspace. Each missing piece prints an `[info]` line with the install command. Informational only (not a hard gap).

### Onboarding + repair

- **CHANGED** `scripts/onboard.sh` calls `install-l3-stability.sh` after bootstrap. New workspaces get the full L3 gate flow on first install.
- **CHANGED** `scripts/repair.sh` runs `install-l3-stability.sh` when doctor reports any G0/G1/G2 piece missing, parameters.toml absent, or λᵢ ≤ 0. Idempotent.

### What this changes operationally

Before: `λ₃ ≈ 0.006` was a citation. The agent could read it in CLAUDE.md and reason about it, but no machine path computed or enforced it.

After: every bstack-using workspace can run `bash scripts/compute-lambda.sh --human` and see the live λ values for its own parameters. `bstack doctor` recomputes on every run. `bstack onboard` installs the four gates. CI fails on `λᵢ ≤ 0`. Git pre-commit blocks excess governance churn. Claude Code agents see warnings when editing L3 files.

The 4-gate flow:

| Gate | Trigger | Action | Blocking? |
|---|---|---|---|
| G0 — Claude Code PreToolUse | Edit/Write to L3 path | Warning to agent + audit log entry | No |
| G1 — git pre-commit | Staged L3 path + over-rate | Block commit (bypassable with --no-verify) | Yes (bypassable) |
| G2 — GitHub Actions on PR | L3 path changed | Comment with λ + rate verdict; fail status if λ ≤ 0 | Yes (if branch protection) |
| G3 — bstack doctor §14 + §15 | Every SessionStart + on demand | Recompute λ + verify wiring | Informational |

### Test plan executed

- `compute-lambda.sh --human` against broomva's `parameters.toml` → all 4 λᵢ match cached (drift ~ 0)
- `compute-lambda.sh` with `γ₃` perturbed from 0.01 → 0.001 → λ₃ = −0.0026; exit 1
- `l3-rate-gate.sh` 24h window against ~/broomva → 0 commits, within budget, exit 0
- `l3-rate-gate.sh --window=2592000` (30-day) → 142 L3 commits, exceeded, exit 1
- `install-l3-stability.sh` against fake workspace → 4 files installed; re-run skipped 3 + idempotent settings.json merge
- `l3-stability-pretool-hook.sh` with `{"file_path": ".../CLAUDE.md"}` → emits reason warning; with `{"file_path": ".../foo.ts"}` → silent approve
- `doctor.sh` against ~/broomva → §14 reports composite ω = 0.006398, all stable; §15 reports G0/G1/G2 missing (informational, since broomva hasn't run `install-l3-stability.sh` yet)

### Why this isn't a new primitive

The four gates are *mechanisms*, not new primitives. The primitive is the existing RCS L3 stability constraint (cited in CLAUDE.md `RCS Hierarchy` section and `Self-Evolution Protocol`). This release implements that constraint in code, where v0.13.0 implemented P11 Empirical operationalization in code. No bstack primitive count change.

---

## 0.13.0 — 2026-05-22

### P11 Empirical operationalization — Dogfood Plan reflex + per-stack cookbook + doctor §13

Closes P11's *operationalization gap*: the discipline of "validate by interacting" was well-defined, but agents lacked a concrete *how* keyed to the tech stack the workspace was instantiated from. This release adds:

- **NEW** `references/dogfood-patterns.md` — per-stack cookbook with surfaces matrix (Tauri+sidecar / Next.js / Expo RN / Rust CLI / REST API / MCP server). Each pattern names the canonical arc, the skill toolkit (Interceptor mandatory for visual deploy verification; gstack, cliclick, screencapture, curl+jq compose per stack), the gotchas observed in production, and the receipt template. Anchored by the Houston dogfood-pattern.html worked example.

- **CHANGED** `references/primitives.md` §P11 — adds reflex rule 7 (Dogfood Plan keyed to detected stack): before substantive work, the agent produces a plan (entry surface · driver · evidence · smoke · end-to-end · receipt anchor) in the response and PR body, citing the per-stack pattern from the cookbook. Companion-reference callout points to the cookbook.

- **CHANGED** `assets/templates/AGENTS.md.template` §P11 — propagates the reflex rule 7 to every new bstack'd project AND stubs a `## Dogfood Plan (Stack: TBD)` block with the row template, so the first substantive feature work has a concrete anchor to fill.

- **CHANGED** `SKILL.md` — surfaces `references/dogfood-patterns.md` in the on-demand reference index alongside the canonical primitive contract.

- **CHANGED** `scripts/doctor.sh` — adds §13 P11 Empirical dogfood-readiness. Auto-detects tech stack from repo signals (Cargo.toml + src-tauri/ → tauri-sidecar; next.config.* → nextjs; app.json + expo → expo-rn; Cargo.toml solo → rust-cli; openapi.* or REST-framework deps → rest-api; mcp.{json,yaml} → mcp-server). Verifies a Dogfood Plan anchor exists at one of three accepted locations (AGENTS.md `## Dogfood Plan`, `docs/dogfood-plan.md`, or PR body). Informational — never blocks (rule-of-three not yet hit; promotion to blocking gate requires ≥3 documented incidents per Crystallize P16).

- **CHANGED** `scripts/onboard.sh` — after bootstrap, auto-detects stack and substitutes the `## Dogfood Plan (Stack: TBD)` placeholder with the detected stack name. Surfaces the cookbook reference in the next-step receipt. Persists detected stack in the initialization marker.

### L3 stability budget — why this isn't P21

P11 already covers "validate by interacting" with full reflex rules. The gap was operationalization (the *how*), not coverage. Adding a 21st primitive for the cookbook would consume L3 stability budget (λ₃ ≈ 0.006) for no policy delta. Instead: sub-rule + cookbook + doctor check at L2 operationalization layer.

### Promotion gating for §13

The §13 check ships as informational (warn-only). Promotion to `policy.yaml` blocking gate requires (a) ≥3 documented incidents where missing Dogfood Plan caused user-visible regression, (b) the unambiguous blocking criterion ("PR has no Dogfood Plan in body"), (c) failure mode named (P11 ritual without substance), (d) L3 stability budget available. Logged in `research/entities/pattern/bstack-engine.md` candidate ledger.

### Companion artifact

Human-readable record of /autonomous flow integration at `~/broomva/docs/reports/2026-05-22-autonomous-flow-achieved.html` (in workspace repo, separate PR). Per P18 Audience: HTML for human reading; this CHANGELOG + the cookbook + the primitives reference stay markdown for agent loading.

---

## 0.12.0 — 2026-05-21

### LLM-as-index wiring — catalog refresh hook + `/kg load` skill doctor checks (BRO-1223)

Wires the workspace-side LLM-as-index architecture into bstack's bootstrap and audit machinery. The workspace ships a Stop hook that regenerates `docs/knowledge-index.md` after each session (so the dense catalog stays fresh without manual `bookkeeping index` invocations) and a Claude skill `/kg load <topic>` that uses the catalog to route the loading agent.

The architectural anchor: at sub-10k-entity scale, the substrate (`research/entities/**/*.md`) fits in any 1M-context model with >95% headroom — the LLM **is** the index. One projection (the catalog), one consumer (the loading agent), inferences fold back into the substrate as commits. No SQLite mirror, no embeddings, no typed-edge schema.

- **CHANGED** `assets/templates/settings.json.snippet` — adds a second `Stop` hook entry pointing at `${BROOMVA_WORKSPACE}/scripts/knowledge-catalog-refresh-hook.sh`, tagged `_bstack_primitive: "P6"`. New installs and `bstack repair` invocations now wire the catalog refresh by default. Composes cleanly with the existing `conversation-bridge-hook.sh` Stop entry — bridge first, catalog second.
- **CHANGED** `scripts/doctor.sh` — section 7 (Primitive mechanisms) gains three new P6 sub-checks:
  - `scripts/knowledge-catalog-refresh-hook.sh` present + executable
  - `docs/knowledge-index.md` exists AND mtime ≤ 48h (catalog freshness gate; warns at >48h with the repair command)
  - `~/.claude/skills/kg/SKILL.md` + `scripts/kg.py` present (the load skill)

  All three are advisory (informational nudges) — they never fail strict-mode CI on missing-skill, because the kg skill is intentionally workspace-local v1 (no GitHub repo, no skills-lock entry) until rule-of-three earns the promotion.

### Cross-repo composition

This release pairs with two workspace-side PRs:
- `broomva/bookkeeping` — adds `cmd_index` (the catalog generator) + `from __future__ import annotations` Py3.9 compatibility fix
- `broomva/broomva` — adds the Stop hook script, wires `.claude/settings.json`, adds AGENTS.md §P6 sub-rule on substrate-edit-as-inference-persistence, ships the `/kg load` skill at `~/.claude/skills/kg/`, mirrors documentation at `docs/skills/kg.md`

### Validation gate

The composite release is validated by the **12-query parity test** documented in the PR body: each of 12 representative graph queries (tag intersection, k-hop neighborhood, shortest path, provenance trace, hub identification, full-text body search, cross-type co-occurrence, etc.) must be answerable by the agent using only `/kg load` + on-demand entity reads, matching the deterministic Python-script baseline.

### Future work

- Promote `broomva/kg` to its own GitHub repo + bstack skills-lock entry once usage exceeds rule-of-three (≥3 sessions with load-bearing `/kg load` invocations)
- Add `bookkeeping index --cache-graph` to memoize the parsed in-memory graph to `~/.cache/broomva/bookkeeping/graph.json` (drops repeat runs from ~315ms to ~5ms)
- Optional sidecar embeddings index at >2k entities (not needed today; pre-mature now)

## 0.11.0 — 2026-05-20

### Live mode for `bstack bench` — Databricks Gateway provider + OpenAI-compatible abstraction (BRO-1211)

Closes the live-mode gap left open by v0.10.0 (BRO-1205). v0.10.0 shipped `StubLiveRunner` + `StubLLMJudgeEvaluator` that raised NotImplementedError. v0.11.0 ships the real thing: an industry-standard provider abstraction with **Databricks Model Serving Gateway** as the first concrete provider. Live mode validated end-to-end against real Databricks Anthropic Claude endpoints (5/5 live tests green; 221 real tokens on a `databricks-claude-haiku-4-5` call; Haiku-agent + Sonnet-judge run reached quality cliff at rc=0).

The contract bstack adopts is **OpenAI Chat Completions API v1** — the de facto LLM standard in 2026, served by Databricks, OpenAI, Anthropic-via-Bedrock, Together, Fireworks, Anyscale, vLLM, llama.cpp, etc. Future providers (anthropic, openai, openai-compat, bedrock) plug in by implementing `Provider.chat()`.

- **NEW** `scripts/bench/providers/` package (stdlib + optional `openai` SDK):
  - `base.py` — `Provider` ABC + OpenAI-compatible `ChatMessage` / `Usage` / `ChatCompletion` types + `ProviderError` / `ProviderNotConfigured` / `ProviderNotInstalled` taxonomy + `estimate_cost_usd()` with per-model pricing table.
  - `databricks.py` — `DatabricksGatewayProvider`: wraps the OpenAI SDK with `base_url = {DATABRICKS_HOST}/serving-endpoints` + `api_key = DATABRICKS_TOKEN`. Mirrors a downstream service's Databricks/OpenAI wrapper pattern. Known models hardcoded: `databricks-claude-{haiku-4-5, sonnet-4, opus-4-5}` + `databricks-meta-llama-4-maverick`.
  - `registry.py` — `get_provider(name, **kwargs)` factory with lazy module loading. Built-in providers: `databricks`, `mock`. Runtime extension via `register_provider()`.
  - `__init__.py` — public API exports.
- **NEW** `references/provider-standards.md` — documents OpenAI-compatible contract bstack adopts, how to add a new provider, P20 model-isolation enforcement rules, and Railway credential-broker invocation pattern.
- **NEW** `tests/bench-providers.test.sh` — 10 offline tests covering unknown-provider error, missing `--model`, mock provider end-to-end (real `chat()` call), P20 violation (rc=8), P20 override rationale captured in config, P20 distinct-models accepted, `DATABRICKS_TOKEN` absent (rc=9), `list_providers()` shape, provider-standards doc presence, public API symbol coverage. All green.
- **NEW** `tests/bench-live.test.sh` — 5 live integration tests (gated by `BSTACK_BENCH_LIVE=1` + `DATABRICKS_HOST` + `DATABRICKS_TOKEN`). Validates: `DatabricksGatewayProvider` instantiates with real creds, minimal `chat()` returns PONG with parseable usage stats, Phase 1 run produces non-canned token counts (real Databricks usage), `LLMJudgeEvaluator` end-to-end (Haiku agent + Sonnet judge), P20 enforcement holds in live mode. **All 5 passed against real Databricks at ship time** — this PR ships proven-working live mode, not stubs.
- **CHANGED** `scripts/bench/agent_runner.py` — `LiveProviderRunner` replaces `StubLiveRunner` (which is kept as legacy fallback). Delegates to a Provider, captures real token usage from `completion.usage`, writes deliverables, estimates cost from per-model pricing table.
- **CHANGED** `scripts/bench/evaluator.py` — `LLMJudgeEvaluator` replaces `StubLLMJudgeEvaluator`. Builds structured judge prompt from rubric criteria, parses JSON verdict (with fallback for prose-wrapped output), computes weighted pass rate, applies 0.6 cliff. Handles judge-side provider errors + parse failures gracefully (no traceback).
- **CHANGED** `scripts/bench/orchestrator.py` — adds `--provider`, `--model`, `--judge-model`, `--allow-same-judge-model RATIONALE` flags. Enforces P20 model isolation: judge model MUST differ from agent model unless explicit override with rationale (captured in `config.json` for audit). New exit codes 8 (P20 violation), 9 (provider not configured), 10 (SDK not installed).
- **CHANGED** `bin/bstack-bench` — surfaces new flags in `--help`; documents new exit codes; adds live-mode invocation examples (direct + Railway credential broker pattern).
- **CHANGED** `tests/bench-mvp.test.sh` — tests #13 + #15 updated for v0.11.0 semantics: live runner / llm-judge without `--provider` now fails *fast* at the CLI layer with rc=2 + "--provider required" instead of reaching the stub. Cleaner error, surfaces missing config before any task runs.

### Design choices

- **OpenAI Chat Completions API is the contract.** Picked because Databricks, OpenAI, vLLM, Together, Fireworks, Anyscale, llama.cpp, and Anthropic-via-Bedrock all serve identical request/response JSON. Choosing the same shape means new providers ship with zero translation layer.
- **`openai` SDK is a soft dependency.** Imported lazily inside `DatabricksGatewayProvider.__init__`; raises `ProviderNotInstalled` with install hint when missing. CI doesn't install it (mock provider covers offline tests). Live runs need it.
- **Railway as credential broker.** Recommended invocation: `railway run --service YOUR_API_SERVICE -- bstack bench run ...`. Credentials never written to disk in the bstack tree. Direct env export works identically.
- **P20 enforcement at CLI layer.** Same model for agent + judge is the same-model-echo-chamber failure mode P20 exists for. Rejected with rc=8 unless `--allow-same-judge-model "rationale"` is passed; rationale is captured in `config.json` for audit.
- **Mock provider is built in.** Deterministic in-process provider; tests + CI never need network or credentials. Same registry, same factory, same API as `databricks`.
- **No `.env` file loading at runtime.** Bstack reads `os.environ`; how vars get there is the caller's concern (Railway, direnv, sops, 1Password, manual export — all work).
- **Downstream pattern mirrored.** `DatabricksGatewayProvider` directly mirrors that service's Databricks/OpenAI wrapper — same base_url construction (`{HOST}/serving-endpoints`), same auth (token as `api_key`), same model name conventions.

### What this enables (next BRO-1205 followups, now unblocked)

- Per-skill telemetry counters can land — substrate now produces real token usage to populate them.
- Crystallize (P16) FIX/DERIVED/RETIRE sub-modes can read from real bench runs, not synthetic numbers.
- Cross-provider benchmarking — agent on Databricks Claude, judge on OpenAI GPT-4o (when `openai` provider lands).
- Cost-per-quality measurement — bench reports now include real `cost_usd` from `estimate_cost_usd()`.

### Test counts

- `tests/bench-mvp.test.sh`: 18 → 18 (unchanged, two assertions retargeted for v0.11.0 semantics)
- `tests/bench-providers.test.sh`: NEW, 10 assertions
- `tests/bench-live.test.sh`: NEW, 5 assertions (gated, ran green at ship time)
- Total: 33 offline + 5 live (gated) = 38 assertions

### Linked artifacts

- Linear: BRO-1211 (this PR); BRO-1205 (predecessor — MVP)
- Spec: `specs/bench-skill-evolution.md` (updated)
- Reference: `references/provider-standards.md` (NEW)
- Downstream mirror: the equivalent Databricks/OpenAI wrapper (reference implementation)

### Cross-Review (P20) round-1 fixes (applied before merge)

Fresh-context subagent scored round-0 at 6.6/10 (below ≥7/10 threshold) and surfaced 3 blocking defects + 2 should-fix items. Round 1 closes all 5 with 6 new adversarial tests + 2 de-rigged existing tests:

- **Defect #1 — budget escape via unknown model.** `agent_runner.py` silently zeroed `cost_usd` for any model absent from `base.py:_COST_TABLE_USD_PER_MILLION`, defeating `--budget-usd`. Fix: orchestrator refuses to start with rc=2 + "not in the cost table" when `--budget-usd` set against an unknown model. Opt-out via `--allow-unknown-cost RATIONALE` captured in config. Test #11 + #12.
- **Defect #2 — resume silently destroyed audit trail.** `orchestrator.py` unconditionally overwrote `config.json` on resume, allowing silent model/provider/judge_model swap mid-run. Fix: on resume, diff incoming args against stored config; rc=2 if any of `{provider, model, judge_model, runner, evaluator}` changed without `--allow-config-drift RATIONALE`. Test #13 + #14.
- **Defect #3 — test rigging.** `bench-providers.test.sh:99` and `bench-live.test.sh:172` accepted `rc=0 OR rc=6` — same harness-can-subtract anti-pattern P20 round-0 flagged on PR #40. Fix: provider tests now assert `tokens=20 + runner=live + config records provider/model`; live judge test now asserts ≥1 clean judge result (no `parse-fail`/`id-mismatch` suffix).
- **Defect #4 — judge ID hallucination silently scored 0.** When the judge returned criterion IDs that didn't match the rubric, `verdicts.get(cid, False)` returned False for every rubric ID → score 0.0 with judge's positive `overall_feedback` preserved verbatim. Fix: `LLMJudgeEvaluator.evaluate` detects set-difference between rubric IDs and judge-returned IDs; on mismatch, evaluator name becomes `llm-judge(id-mismatch)` and feedback is prefixed `[ID-MISMATCH]` listing unrecognized + missing IDs. Test #15.
- **Defect #5 — `max_tokens=2048` hardcoded.** No CLI override → silent truncation of large deliverables or many-criteria judge verdicts. Fix: `--max-tokens` + `--judge-max-tokens` CLI flags, default 2048, threaded through `get_runner` + `get_evaluator`. Test #16.

Test count: provider tests 10 → 16 (+6 adversarial). Live tests still 5/5 against real Databricks, with the judge assertion now substantive ("3 task(s) judged cleanly").

## 0.10.0 — 2026-05-20

### Skill-evolution benchmark substrate (BRO-1205)

Closes the **Empirical (P11)** substrate gap. Before 0.10.0, bstack had L3 stability margins (λ₃ ≈ 0.006) and a 20-primitive composition graph but **no empirical performance number** — every P-primitive promotion was faith-based. 0.10.0 ships the harness that makes those claims falsifiable.

Origin: HKUDS/OpenSpace research dive (see `research/entities/project/openspace.md` + `research/notes/2026-05-20-openspace-evolver-synthesis.md` in the consuming workspace). OpenSpace's `gdpval_bench/` shipped 4.2× higher earned income vs ClawWork baseline + 46% Phase 2 token reduction on GDPVal; this is the bstack-native port of that substrate, refactored to drop OpenSpace coupling and apply P20 Cross-Review discipline (judge model MUST differ from agent model).

- **NEW** `scripts/bench/` Python package (stdlib only — zero third-party deps):
  - `orchestrator.py` — two-phase loop (Phase 1 cold → snapshot skills → Phase 2 warm → compare). Subcommands: `run | compare | tasks list | status`. Resume support via `--resume <run-id>`. Budget cap via `--budget-usd N` (exit 4 when exceeded). All-tasks-failed → exit 6.
  - `task_loader.py` — `Task` dataclass + JSONL loader. `BSTACK_BENCH_TASKS_DIR` env override for tests.
  - `agent_runner.py` — `DryRunRunner` (canned, deterministic, $0 cost) + `StubLiveRunner` (clear NotImplementedError pointing to spec). Pluggable contract for future `claude-code`/`codex`/`vanilla-anthropic` runners.
  - `evaluator.py` — `RubricMatchEvaluator` (deterministic rubric checks: `has_section` / `sentence_count_at_least` / `bullet_count_at_least` / `contains_any`) + `StubLLMJudgeEvaluator` for the future LLM judge. 0.6 quality cliff (matches OpenSpace + ClawWork policy: `quality < 0.6` → payment = 0).
  - `tasks/bstack-smoke.jsonl` — 3 hand-written bstack-themed tasks (Linear ticket triage, PR diff summary, primitive-symptom matching) with simple rubrics.
- **NEW** `bin/bstack-bench` — bash dispatcher. Mirrors `bstack-crystallize`'s shape. Robust Python interpreter discovery (PATH lookup + well-known absolute install paths for restricted-PATH environments).
- **NEW** `tests/bench-mvp.test.sh` — 14-assertion smoke test verifying: dispatcher `--help`, task set discovery, exit code shape (2/3/4/5/6), JSONL result schema, comparison + REPORT.md generation, Phase 2 token ratio < 1.0 + Δquality ≥ 0 (canned dry-run deltas), `compare` without args picks latest, `status` lists runs, budget cap behavior, live-stub-runner clear migration message, skill-snapshot tarball creation.
- **CHANGED** `bin/bstack` — dispatcher: `bench` subcommand wired alongside `crystallize`; usage text updated.
- **CHANGED** `SKILL.md` — Quick start section lists `/bstack bench` triplet.

### Design choices

- **Stdlib only.** No `anthropic`, no `litellm`, no third-party deps. Matches `crystallize.py`'s discipline. CI runners ship Python 3.10+; macOS dev fallback probes `/opt/homebrew/bin/python3.X` directly.
- **Dry-run is the default.** v0.10.0 ships rubric matching + canned responses; live mode is a stub with a clear migration message ("install anthropic SDK + set ANTHROPIC_API_KEY"). This is the responsible /autonomous path — the substrate is exercisable for free; live mode opt-in flips on when SDK+key are wired in a future PR.
- **Two-phase protocol from OpenSpace, not the SQLite content-snapshot+diff lineage.** Git already gives us lineage on entity pages + skills; we don't need OpenSpace's content-snapshot SQLite schema.
- **0.6 quality cliff preserved** (OpenSpace + ClawWork compatibility). Payment is $0 below cliff, full `task_value_usd` above.
- **Skill snapshot is synthetic in dry-run.** `_simulate_phase1_skill_dir()` mints a tiny fake `phase1-skills/` between phases so the snapshot tarball path is exercised without touching `~/.claude/skills/`.
- **P20 Cross-Review forward compatibility.** The evaluator docstring documents the upcoming constraint: judge model MUST differ from agent model. Enforcement lands when the LLM judge stub is replaced.
- **State location follows bstack convention.** `~/.config/bstack/bench/runs/<run-id>/` (mirrors `~/.config/broomva/p7/`, `~/.config/broomva/p8-janitor/`). Override via `BSTACK_BENCH_HOME` env var (used by tests).

### What this enables

- Future PRs can wire FIX/DERIVED/RETIRE sub-modes of Crystallize (P16) — extending P16 from CAPTURED-only to all four sub-modes (the OpenSpace decomposition). Per-skill telemetry counters (`total_selections / total_applied / total_completions / total_fallbacks`) and metric-driven evolution triggers are the next layer; this PR is the measurement substrate they build on.
- The `live` runner stub is the integration point for the Anthropic SDK / `claude --print` subprocess path. Once wired, the same harness runs real-LLM benchmarks against any bstack-instrumented agent.
- The substrate composes with P9 (`p9 watch` long-running benches), P12 (`persist iterate` multi-hour campaigns), and P19 (Orchestrate cube cell selection for bench shape).

### Linked artifacts (in the consuming workspace, not in this repo)

- Spec: `bstack/specs/bench-skill-evolution.md`
- Project entity: `research/entities/project/openspace.md` (9/9 Nous)
- Concept entity: `research/entities/concept/skill-self-evolution.md` (7/9 candidate)
- Synthesis: `research/notes/2026-05-20-openspace-evolver-synthesis.md`
- Linear ticket: BRO-1205

### Cross-Review (P20) round-1 fixes (applied before merge)

A fresh-context subagent under devil's-advocate brief scored the first push at 5/10 (below the ≥7/10 P20 threshold) and surfaced four correctness defects + dead code. Round 1 closes all four with adversarial tests (one per defect, written to falsify the bug existed, not to confirm the fix works):

- **Defect #1 — evaluator stub leaked raw traceback.** `_run_task` caught `NotImplementedError` from `runner.run` but not `evaluator.evaluate`. `--evaluator llm-judge` now exits 6 with a clean stderr migration message, mirroring the runner path. Test #15.
- **Defect #2 — budget cap broken on resume.** `spent` initialized at 0.0 in `cmd_run`, ignoring prior-session costs in the existing JSONL. `--resume --budget-usd 0.01` could spend a fresh \$0.01 each session. Fixed: when `--resume`, sum `cost_usd` from every existing phase-results row before the phase loop. Refuses to start if prior cost already exceeds budget. Test #16.
- **Defect #3 — aggregate double-counted resumed tasks.** `_read_existing_results` returned every JSONL row; a task that failed then re-ran successfully produced two rows under the same `task_id`, inflating `task_count` and `total_tokens`. Fixed: last-write-wins dedup by `task_id` in `_read_existing_results`. Resume-completion contract preserved (success row, if any, is last). Test #17.
- **Defect #4 — compare emitted phantom regression on phase-1-only runs.** `_emit_compare` accepted empty phase2 lists and reported "Phase 2 = 0 tokens, Δquality = -0.8" — noise masquerading as data. Fixed: refuse to compare with exit 7 + clear message when either phase is empty. Test #18.
- **Cleanups.** Removed dead `--workers` argparse flag, unused `asdict` + `EvaluationResult` imports, dead `tasks.set_defaults(func=cmd_tasks)` (subparser `required=True` makes it unreachable), and the `# pragma: no cover (defensive)` slop tell.

Test count: 14 → 18 assertions. New exit code 7 documented in dispatcher + orchestrator headers.

## 0.9.5 — 2026-05-18

### Crystallization detection (Phase 7 of substrate completion)

Closes substrate-completion gap **4.4.1** — until now, P16 (rule-of-three crystallization) ran in the user's head. Phase 7 ships machine-assist: `bstack crystallize candidates` scans `docs/conversations/*.md` for patterns that recur in ≥3 distinct sessions with explicit failure-mode and acknowledgement signals. Candidates are surfaced for human approval; the substrate **never** auto-promotes a primitive.

- **NEW** `scripts/crystallize.py` — rule-of-three pattern detector (Python). Heuristics per spec §6 Phase 7:
  - Phrase recurs in ≥`--min-sessions` distinct conversation files (default 3)
  - ≥1 occurrence co-locates within a 200-char window of a failure-mode keyword (`failed`, `orphaned`, `race`, `regression`, `shipped broken`, …)
  - ≥1 occurrence co-locates with a repetition-acknowledgement keyword (`again`, `twice`, `third time`, `recurring`, `had to redo`, …)
  - Substring suppression: keep shorter phrase when it strictly recurs more often than a longer one (the longer is a phrasing variant; the shorter is the recurring kernel)
  - n-gram window: 2–4 tokens; 2-grams require both tokens be content (no stop-words); 3+-grams reject stop-word prefix or suffix and require ≥⌈n/2⌉ content tokens
  - Citation excerpts are scrubbed for common secret patterns (`sk-…`, `ghp_…`, `xoxb-…`, AWS/GCP keys, JWTs, generic `password:`/`token:` assignments) before emission — excerpts may flow into PR comments and CI artifacts
  - Failure/ack keyword lists overridable via `CRYSTALLIZE_FAILURE_KEYWORDS` / `CRYSTALLIZE_ACK_KEYWORDS` env vars
- **NEW** `bin/bstack-crystallize` — thin bash dispatcher; delegates to `scripts/crystallize.py`. Defaults `--conversations` to `$BSTACK_CONVERSATIONS` → `$BROOMVA_WORKSPACE/docs/conversations` → `$PWD/docs/conversations`.
- **NEW** `bstack crystallize candidates [--json] [--conversations <dir>] [--min-sessions <N>] [--limit <N>]` — surface detected candidates with citations + signal summaries.
- **NEW** `bstack crystallize promote <slug> [--json]` — draft a primitive scaffold (auto-detected pattern + failure mode + ack signals + citations + P16 manual-gate checklist). Explicitly **does not** auto-merge a primitive; the scaffold is a starting point, not a decision.
- **NEW** `tests/canary/05-crystallize.test.sh` — 14 assertions covering: fixtures present, `--help` lists both subcommands, `--json` shape, known squash-merge-race pattern surfaces at ≥3 sessions, `--min-sessions=99` returns 0 (no false positives), promote scaffold contains DRAFT + auto-merge disclaimer + P16 reference, unknown subcommand exits 2, missing conversations directory exits 3, unknown promote slug exits 4.
- **NEW** `tests/fixtures/conversations/{positive-1..4,negative-1..2}.md` — 4 fixtures sharing the `squash merge race` rule-of-three pattern + 2 negative fixtures (no recurrence / no failure-mode signal).
- **CHANGED** `bin/bstack` — dispatcher: `crystallize` subcommand wired alongside `skills`; usage text updated.

### Design choices

- **Detection, not promotion.** Phase 7's contract is that P16 stays a deliberate human decision. The scaffold output explicitly disclaims auto-merge and surfaces the four manual P16 gates (concrete mechanism, stated invariant, stated failure mode, short name).
- **Bounded false-positive risk.** Per the spec §8 risk table, the failure mode is *false-positive ritual detection*. Mitigation: candidates are surfaced for human review; the substring-suppression rule keeps the recurring kernel rather than every phrasing variant; the failure-mode + ack co-occurrence filter rejects phrases that recur without an actual problem signal.
- **No new dependencies.** Pure Python stdlib + standard `jq` (already a canary-suite dependency). The detector runs on the same Python interpreter that runs `scripts/wave.py` and the `measure-*.sh` setpoint scripts.

### SLO targets (introduced)

- `bstack crystallize candidates` (fixtures, ~6 files): p50 < 200ms, p99 < 1s
- `bstack crystallize candidates` (workspace, ~50 files): p50 < 2s, p99 < 5s
- `bstack crystallize promote <slug>`: p50 < 200ms, p99 < 1s (re-runs detection then formats one candidate)

### Exit codes

- `0` success (zero or more candidates surfaced)
- `2` invalid arguments / unknown subcommand
- `3` conversations directory missing
- `4` `promote` slug not found in current candidate set

### Out of scope for v0.9.5 (deferred)

- Setpoint-history-driven trend detection (open question §10.1)
- Cross-workspace candidate aggregation (depends on Phase 8 federation)
- Auto-PR drafting via `gh pr create` from `crystallize promote` (deliberate — keeps P16 a manual decision)

## 0.9.0 — 2026-05-18

### Vendored upgrade path + canary suite (Phase 6 of substrate completion)

Closes two v1.0 blockers from the substrate completion spec (§4.3.2, §4.6.2). Vendored installs (`npx skills add` produces these — no `.git`) can now self-upgrade via release tarball + sha256 verification + atomic swap. The canary suite verifies the substrate's load-bearing contracts hold on a fresh install — runs on every PR.

- **NEW** `bstack upgrade --self` for vendored installs (extends `bin/bstack` `bstack_upgrade_vendored`):
  - Downloads `bstack-vX.Y.Z.tar.gz` from the GitHub Release
  - Downloads matching `.sha256` sidecar
  - **Mandatory** sha256 verification — no `--skip-sha256` flag; fail-closed on mismatch
  - Atomic swap via `mv current → .bak`, `mv new → install`; rollback on swap failure
  - `BSTACK_DRY_RUN=1` env override prints the plan without writing
  - Falls back to manual `npx skills add` guidance if tarball missing (pre-v0.9.0 releases)
  - Structured log at `~/.bstack/auto-upgrade.log`
- **CHANGED** `.github/workflows/release.yml` — new `Package + publish vendored upgrade tarball` step:
  - Builds `bstack-vX.Y.Z.tar.gz` from the in-repo skill payload (excludes `.git`, `.github`, `tests`, worktree dirs)
  - Uses `tar --sort=name` for byte-deterministic tarballs
  - Computes sha256, uploads tarball + sha256 sidecar via `gh release upload --clobber`
- **NEW** `tests/canary/01-fresh-bootstrap.test.sh` — Plant Contract verification on a fresh workspace (10 assertions: bootstrap exits 0, governance files scaffold, hooks wired for SessionStart/Stop/PreToolUse, doctor produces expected summary, doctor exits 0 per HC-1)
- **NEW** `tests/canary/02-metrics-pipeline.test.sh` — Phase 1 (v0.4.0) end-to-end: collect produces valid JSON, latest.json written, observe single-setpoint returns id-matched output
- **NEW** `tests/canary/03-status-surface.test.sh` — Phase 2 (v0.5.0) end-to-end: 7 core sections render, --json shape valid, --setpoint deep-view, --aggregate Phase 8 placeholder
- **NEW** `tests/canary/04-schemas-validate.test.sh` — Phase 3 (v0.6.0) contracts: 4 schemas valid draft-07, primitives.yaml validates, companion-skills.yaml validates, policy.yaml.template validates (top-level shape + flat-schema parts)
- **CHANGED** `.github/workflows/ci.yml` — new `canary` job gated on `lint` + `doctor`; installs jq + jsonschema + PyYAML; runs `tests/canary/*.test.sh`

### SLO targets (introduced)

- `bstack upgrade --self` (vendored, cold network): p50 < 30s, p99 < 60s
- canary suite (4 tests, sequential): p99 < 30s

### Supply-chain safety

- sha256 verification mandatory — no bypass flag
- Atomic swap with `.bak` rollback on failure
- Tarball excludes ephemeral state and CI tooling — only the canonical skill payload ships
- Backup retained until swap completes successfully

### Out of scope for v0.9.0 (deferred to v0.9.1)

- Cosign signature verification — sha256 covers the principal integrity concern; cosign adds publisher identity verification
- `bstack reproduce` subcommand (drift detection vs fresh-install reference)
- Canary tests 05-08 (skills auto-install, gates audit, release pipeline E2E) — ship as Phase 4-6 deliverables stabilize

## 0.8.0 — 2026-05-18

### Doctor extensions + pre-existing test fixes (Phase 5 of substrate completion)

`bstack doctor` now lints gate-enforcement consistency, and the two pre-existing tests that were excluded from the CI suite since 0.2.3 are fixed and back in the gate. The full `tests/*.test.sh` suite runs on every PR.

- **CHANGED** `scripts/doctor.sh` — new **Section 11: gate enforcement type validation**. For every blocking/governed gate in `.control/policy.yaml`, verifies the gate has either a `pattern` (regex for hook enforcement), an `enforcement.spec` (named runtime check), or a `measurement` (description of how compliance is verified). Advisory / soft / warn severities exempt. Catches gates declared blocking with no mechanism behind them (Gap 4.2.1).
- **CHANGED** `scripts/bootstrap.sh` — honors `BSTACK_SKIP_SKILLS=1` env to skip the npx skill-install loop. Used by CI fixtures and workspace operators wanting a governance-only bootstrap.
- **FIX** `tests/template_lockstep.test.sh` — `assert_contains` is now **case-insensitive** (`grep -iqF`). Canonical word can appear capitalized at sentence start (e.g. "Twenty irreducible primitives" in SKILL.md description) without breaking the lockstep contract — the test only cares the token + count are consistent across files. 15/15 now passing locally and in CI.
- **FIX** `tests/onboard.test.sh` — `run_onboard` now sets `BSTACK_SKIP_SKILLS=1` so `bootstrap.sh` short-circuits the network-bound `npx skills add` loop. Without it T3+ would block on the install loop and hang in CI. 8/8 now passing.
- **CHANGED** `.github/workflows/ci.yml` — drops the vetted-test allowlist. The `tests/*.test.sh` glob runs every test file on every PR. Removes the technical debt the allowlist was carrying since v0.2.3.

### Live verification against this workspace

```
$ bstack doctor (Section 11)
  [ok] all 12 declared gates have enforcement type (pattern / runtime_check / measurement)
```

### Closes gaps from substrate completion spec §4

- **4.2.1** — soft gates advisory without enforcement → doctor §11 makes the requirement machine-checkable
- **4.6.3** — vetted test allowlist → full suite runs now

### Out of scope (deferred)

The original Phase 5 spec included six more deliverables; this PR keeps focus on the high-impact items shipping fixes for the persistent technical debt. Deferred to **0.8.1 / Phase 5.1**:

- Doctor §12 (reflexive-primitive compliance sampling from `docs/conversations/`)
- Doctor §13 (skill roster lockstep — `SKILL.md` ROSTER ↔ `references/companion-skills.yaml`)
- `scripts/control-gate-hook.sh` moved into bstack (Gap 4.2.5 — currently workspace-only)
- `~/.bstack/gate-audit.jsonl` bypass-attempt log (Gap 4.2.4)
- `SLOs.md` consolidated latency budgets document
- `auto_merge` `p20_score >= 7` requirement for substantive PRs (Gap 4.2.3 — depends on `/cross-review` skill instrumentation)

The deferred items are each meaningful but composable; the 0.8.0 cut focuses on the test-debt closure since that gates everything downstream (canary suite in Phase 6 needs the full `tests/*.test.sh` running first).

### SLO targets

- `bstack doctor` end-to-end (full 11 sections): p50 < 1s, p99 < 3s
- Section 11 alone (12-gate fixture): p50 < 100ms, p99 < 500ms

Spec reference: §6 Phase 5 of [specs/2026-05-18-substrate-completion.md](specs/2026-05-18-substrate-completion.md).

## 0.7.0 — 2026-05-18

### Companion skill auto-install (Phase 4 of substrate completion)

The 31-skill companion roster is now a canonical YAML file with a `bstack skills` subcommand that installs, checks, and lists. Closes the install-the-roster gap — previously the bash `ROSTER=(...)` array in `SKILL.md` was *checked* but never *installed*.

- **NEW** `references/companion-skills.yaml` — **canonical companion-skill roster** (31 skills). Per entry: `name`, `repo`, `category`, optional `primitive` (P-id this skill embodies), optional `required` flag, `introduced_in`, `description`. Single source of truth.
- **NEW** `schemas/companion-skills.v1.json` — JSON Schema for the roster YAML.
- **NEW** `bin/bstack-skills` — roster manager subcommand dispatcher:
  - `bstack skills install [--all] [--interactive] [--required-only] [--dry-run]` — installs missing (or all) skills via `npx --yes skills add <repo>`. Idempotent default (skip already-installed). `--dry-run` shows what would happen. `--required-only` installs the `required: true` subset only (fast onboarding path).
  - `bstack skills status [--json]` — text or JSON output of installed/missing/total + per-skill version (reads `~/.agents/skills/<name>/VERSION` or `SKILL.md` frontmatter).
  - `bstack skills list [--json] [--required-only]` — print declared roster without touching filesystem.
- **EDIT** `bin/bstack` — register `skills` subcommand + new help entry under `Observability:`.
- **NEW** `tests/skills-roster.test.sh` — 8 fixture-based tests covering: YAML validation, list count, `--required-only` filter, list `--json` shape, status text + JSON, install `--dry-run` non-invocation, install with mock-npx invocation tracking. Added to vetted CI suite.

### Env overrides

- `BSTACK_SKILLS_YAML` — override roster YAML path (test fixtures)
- `BSTACK_NPX_CMD` — override the `npx --yes skills add` invocation (test mocks)
- `BSTACK_DIR` — override bstack root

### Closes gaps from substrate completion spec §4

- **4.3.1** — 31 companion skills checked but not auto-installed → `bstack skills install` shipped
- **4.4.4** — ROSTER count drift ("27" descriptor vs 31 array entries) → canonical YAML resolves; `SKILL.md` ROSTER stays in place for backward compat (broomva.tech install script depends on it; CI lint catches drift in future phase)

### Out of scope (deferred)

- `references/primitives.md` regen from `primitives.yaml` (Phase 3 deferred to follow-up — same pattern applies here for `SKILL.md` ROSTER ↔ `companion-skills.yaml`)
- `bstack onboard --json <answers>` for pre-filled onboarding (mentioned in Phase 4 spec but separable; will land in 0.7.1 if needed)
- `scripts/bootstrap.sh` calling `bstack skills install --suggest` automatically — current behavior is informational (status + list); auto-install on first-time setup would surprise users. Deferred to Phase 5 doctor-extensions PR which can add a confirm-and-install flow.

### SLO targets (introduced)

- `bstack skills install` (clean machine, 31 skills): p50 < 60s, p99 < 180s (network bound)
- `bstack skills status` (filesystem-only): p50 < 200ms, p99 < 500ms
- `bstack skills list`: p50 < 100ms, p99 < 300ms (YAML parse only)

Spec reference: §6 Phase 4 of [specs/2026-05-18-substrate-completion.md](specs/2026-05-18-substrate-completion.md).

## 0.6.0 — 2026-05-18

### Schema versioning + canonical primitive registry (Phase 3 of substrate completion)

The substrate's declarative surfaces (`.control/policy.yaml`, primitive metadata) are now schema-versioned. Workspaces can be validated against the bstack contract via `bstack doctor` (extended) — and migrations are framework-ready for future v2.

- **NEW** `schemas/setpoint.v1.json` — single setpoint shape (id pattern, target, alert bands, severity, owner, introduced_in).
- **NEW** `schemas/gate.v1.json` — single gate shape (id, rule, pattern, enforcement, severity, profiles, bypass_audit).
- **NEW** `schemas/primitives.v1.json` — primitive registry shape (id, short_name, mechanism, invariant, failure_mode, rule_of_three, skill_repo, introduced_in).
- **NEW** `schemas/policy.v1.json` — full `.control/policy.yaml` shape composing setpoint + gate via `$ref`.
- **NEW** `references/primitives.yaml` — **canonical machine-readable registry of all 20 primitives**. Single source of truth. Validates against `primitives.v1.json`. Each entry carries id, short_name, mechanism.type + .spec, invariant, failure_mode, introduced_in.
- **NEW** `assets/templates/METALAYER.md.template` — bstack-shipped METALAYER template scaffolded by `bstack bootstrap`. Was previously workspace-only; closes Gap 4.1.4 from the substrate completion spec.
- **NEW** `scripts/migrate.sh` — schema migration framework. `v1 → v1` is identity (no-op); future `vN → vN+1` migrations registered via dispatch table. Backs up policy.yaml to `.bak.<epoch>` before any structural change. Respects `--dry-run` and `--apply-all`.
- **CHANGED** `scripts/doctor.sh` — new **Section 10: schema validation**. Validates `references/primitives.yaml` against `primitives.v1.json` and workspace `.control/policy.yaml` against `policy.v1.json` (with `$ref` resolver). Degrades gracefully when `python3` / `jsonschema` / `PyYAML` are absent.
- **NEW** `tests/schema-validation.test.sh` — 8 fixture-based tests: all 4 schemas valid draft-07, primitives.yaml validates, policy.yaml.template validates, invalid setpoint/gate/primitive rejected, migrate.sh v1→v1 no-op, migrate.sh `--dry-run` is non-mutating. Added to vetted CI suite.

### Backward-compat consideration

The current `policy.yaml.template` uses `severity: warn` and (in some downstream workspaces) `severity: soft`. To accept these in v1 without breaking existing workspaces, both schemas list them as v1-era synonyms (canonical: `informational` and `advisory`). Schema v2 will enforce canonical names — a migration in `scripts/migrate.sh` will rename automatically.

### What's NOT included this PR

- `references/primitives.md` auto-generation from `primitives.yaml` — deferred to a follow-up. The YAML is the canonical machine-readable source; the prose `.md` remains hand-written for now. Generator could be added in v0.6.1 if drift becomes an issue.
- `validate-release.yml` schema-check extension — `bstack doctor` Section 10 covers the local check; a CI-side gate is deferred to Phase 5 (doctor extensions in CI lane).

### Closes gaps from the substrate completion spec

- 4.1.4 — `METALAYER.md` workspace-only → now templated
- 4.4.2 — no policy.yaml schema → 4 schemas shipped
- 4.4.3 — no deprecation path for retired primitives → `deprecated_in` / `retired_in` fields added
- 4.6.1 — contracts not formalized as schemas → 4 schemas formalize 4 of the 8 contracts (Setpoint, Gate, Primitive, Plant-via-policy.yaml)

### SLO targets (introduced)

- `bstack doctor` schema validation: p99 < 2s (4 schemas, ~20 primitives, 15 setpoints, 11 gates).
- `scripts/migrate.sh` v1→v1 identity: p99 < 200ms.
- CI schema validation step: p99 < 5s.

Spec reference: §6 Phase 3 of [specs/2026-05-18-substrate-completion.md](specs/2026-05-18-substrate-completion.md).

## 0.5.0 — 2026-05-18

### Substrate status surface (Phase 2 of substrate completion)

The metrics pipeline shipped in v0.4.0 now has a readable face. A single command surfaces substrate health across 8 dimensions — Plant, Setpoints, Gates, Primitives, Companion skills, Bridge, RCS stability, Last upgrade — in colored text for humans or JSON for tooling.

- **NEW** `bin/bstack-status` — health summary dispatcher.
  - `bstack status` — colored text summary (ANSI-aware, TTY-detecting; `--no-color` opt-out).
  - `bstack status --json` — single JSON object: `{bstack_version, workspace, profile, generated_at, setpoints, summary}` with `summary` carrying derived counts (`setpoints_in_target`, `primitives`, `gates_total`, `gate_bypass_attempts_24h`, `rcs_l3_lambda`, `last_upgrade`). Intended for CI / external consumers / status badges.
  - `bstack status --setpoint S<n>` — detailed single-setpoint view (text or `--json`).
  - `bstack status --aggregate` — placeholder for Phase 8 federation; exits 3 with explanation.
  - `--no-collect` — render from cached `~/.bstack/metrics/latest.json` even if stale (default behavior auto-runs `bstack metrics collect` when the cache is missing or > 5 min old).
- **EDIT** `bin/bstack` — register `status` subcommand. New `Observability:` `--help` line.
- **NEW** `tests/status-surface.test.sh` — 8 fixture-based tests covering: all 8 sections render, `--json` shape, `--setpoint` text + JSON modes, unknown-setpoint error, `--aggregate` placeholder, `--no-color` strips ANSI, auto-collect on stale cache. Added to vetted CI suite.

### Composition with v0.4.0

`bstack-status` is a pure reader. It calls `bstack metrics collect` itself when needed so users running `bstack status` cold (e.g. fresh install) still see a populated panel. Cache TTL (5 min for status's own collection trigger; 60s for metrics's own cache) keeps repeated invocations cheap.

### Data sources

| Section | Source |
|---|---|
| Plant | derived from S11 (governance files) + S12 (hooks wired) in `~/.bstack/metrics/latest.json` |
| Setpoints | all setpoints in `latest.json`, classified vs alert thresholds, counted as `in_target/measured` |
| Gates | grep on `.control/policy.yaml` for `^\s+- id: G[0-9]+` |
| Primitives | grep on `CLAUDE.md` (workspace) or `assets/templates/CLAUDE.md.template` for primitive table rows; falls back to 20 |
| Companion skills | S10 in `latest.json` |
| Bridge | S13 in `latest.json` |
| RCS stability | parse `~/<workspace>/research/rcs/data/parameters.toml` for `l3` lambda (gracefully degrades when absent) |
| Last upgrade | `~/.bstack/just-upgraded-from` (if present) + `~/.bstack/last-update-check` cache |

### Bug fix from earlier development (caught in smoke)

The first iteration of `primitive_count()` used `grep -cE PATTERN file || echo 0` which double-emits `"0\n0"` on BSD/macOS grep (where `grep -c` exits 1 on zero matches AND outputs `0`). Replaced with `|| true` + `tr -d` whitespace + default. Same fix applied to `gate_count()` and `gate_bypass_count_24h()`. The regex was also corrected from `^\| \*\*P[0-9]+\*\*` (matches no rows) to `^\| P[0-9]+ \|` (matches actual table format).

### SLO targets (introduced)

- `bstack status` (cached metrics): p50 < 500ms, p99 < 1s
- `bstack status` (cold, auto-collects first): p50 < 2.5s, p99 < 6s
- `bstack status --setpoint <S-id>`: p50 < 100ms, p99 < 300ms (single jq read)

Spec reference: §6 Phase 2 of [specs/2026-05-18-substrate-completion.md](specs/2026-05-18-substrate-completion.md).

## 0.4.0 — 2026-05-18

### Setpoint measurement pipeline (Phase 1 of substrate completion)

The first measurable substrate. Every setpoint declared in `.control/policy.yaml` that the substrate can compute now has a measurement script, and a new top-level CLI surfaces them.

- **NEW** `bin/bstack-metrics` — the measurement dispatcher.
  - `bstack metrics collect [--no-cache] [--json]` — runs every `scripts/metrics/measure-S<n>.sh` discovered in the bstack install, aggregates outputs into `~/.bstack/metrics/latest.json` under `{generated_at, setpoints}`. TTL-cached (default 60s).
  - `bstack metrics observe <S-id>` — single-setpoint JSON to stdout. Useful for `--setpoint` queries in Phase 2's `bstack status`.
  - Per-script timeout: 2s (configurable via `BSTACK_METRICS_TIMEOUT`). Failing scripts produce `{value: null, error: <kind>}` rather than blocking the whole run.
- **NEW** `scripts/metrics/measure-S<n>.sh` — six substrate-measurable setpoints from `.control/policy.yaml`:
  - `S10 bstack_skills_installed` — union count under `~/.agents/skills` + `~/.claude/skills`.
  - `S11 governance_files_present` — checks CLAUDE.md + AGENTS.md + METALAYER.md + .control/policy.yaml + schemas/. Reports missing list.
  - `S12 hooks_wired` — pre-commit + Stop hook + PreToolUse hook. Reports present/missing arrays.
  - `S13 bridge_freshness_seconds` — mtime of `~/.cache/broomva-bridge-stamp`. `null` with `error: stamp-missing` when never run.
  - `S14 conversation_sessions_indexed` — count of `docs/conversations/session-*.md`.
  - `S15 pii_redaction_active` — greps `_redact_pii`/`redact_pii`/`redactPII` in the workspace bridge script. Returns `1` (true) or `0` (false).
- **EDIT** `bin/bstack` — register `metrics` subcommand in the dispatcher. New `Observability:` section in `bstack --help`.
- **NEW** `tests/metrics-pipeline.test.sh` — 7 fixture-based tests covering: aggregate shape, single-setpoint observe, TTL cache honored, --no-cache bypass, per-script JSON validity + id matching, missing-script error, top-level JSON output shape. Added to vetted CI suite.
- **EDIT** `VERSION` → `0.4.0`.

### Output contract

Each `measure-S<n>.sh` emits one line of JSON on stdout matching:

```json
{
  "id": "S<n>",
  "name": "<snake_case_setpoint_name>",
  "value": <number|bool|null>,
  "target": <number|null>,
  "alert_below": <number>,   // OR alert_above
  "severity": "blocking" | "informational",
  "unit": "count" | "seconds" | "bool" | "ratio",
  "... optional fields ..."
}
```

The aggregate `latest.json` wraps these in:

```json
{
  "generated_at": "<iso8601>",
  "setpoints": {
    "S10": { ... },
    "S11": { ... },
    "...": { ... }
  }
}
```

This shape is informal in v0.4.0 and formalized via JSON Schema in v0.6.0 (Phase 3).

### Out of scope (Phase 1)

S1, S2, S4, S5, S6, S7, S8, S9 — measurement requires substrate-external infrastructure (CI history, EGRI runtime, shield instrumentation). They're simply absent from the metrics output until later phases stand up the supporting telemetry. Their presence in `policy.yaml` remains declarative.

### SLO targets (introduced this release)

- `bstack metrics collect` (full, cold): p50 < 2s, p99 < 5s
- `bstack metrics observe <S-id>` (single): p50 < 200ms, p99 < 1s
- Per-script timeout: 2s, fail-soft to structured error

Spec reference: §6 Phase 1 of [specs/2026-05-18-substrate-completion.md](specs/2026-05-18-substrate-completion.md).

## 0.3.1 — 2026-05-18

### Auto-release on merge-to-main

Closes the last manual step in the release workflow. When a PR bumping VERSION merges to main, GitHub Actions now tags `vX.Y.Z` and creates the GitHub Release automatically — using the matching `## X.Y.Z` section of `CHANGELOG.md` as the release body.

- **NEW** `.github/workflows/release.yml` — triggers on `push: branches: [main]` with `paths: [VERSION]`. Reads VERSION, checks if `vX.Y.Z` already exists (idempotent: skips silently if so), extracts the matching CHANGELOG section, creates the annotated tag, pushes it, and runs `gh release create`. The release title is the first `### ` heading inside the section, falling back to the tag. Composes with `validate-release.yml` (PR gate) so this workflow trusts that the merged VERSION is semver, monotonic, and has a CHANGELOG section.
- **CHANGED** `bin/bstack` `release tag` — the clean-tree precondition now only blocks on **modified or staged tracked files**. Untracked files (e.g. workspace-level `.agents/`, `skills-lock.json`, scratch artifacts) no longer prevent the manual helper from running, so it works in a normal development checkout. The error message now lists the offending paths instead of saying "dirty" with no detail.

### Self-validation

This release validates itself: when this PR merges, `release.yml` fires for the first time and creates v0.3.1 automatically — no manual tag or `gh release create` needed.

## 0.3.0 — 2026-05-18

### SessionStart auto-upgrade (push-to-main → live-on-next-session)

bstack now upgrades itself in the background when you start a new Claude Code session, provided you have a git-checkout install and have not opted out. Previously the update check only fired when the user invoked `/bstack` — installs that never invoked the skill stayed pinned forever.

- **NEW** `scripts/bstack-autoupdate-hook.sh` — SessionStart hook. Calls `bstack-update-check` (cached, ≤ 5s curl), and if `UPGRADE_AVAILABLE` is reported, runs `git stash && git fetch && git reset --hard origin/main` in the background so the next Claude session picks up the new release. Writes `~/.bstack/just-upgraded-from` so the preamble's `JUST_UPGRADED` path fires. Log at `~/.bstack/auto-upgrade.log`.
- **CHANGED** `assets/templates/settings.json.snippet` — adds the new SessionStart entry (tagged `_bstack_primitive: "P7"`, timeout 10s, ordered before the existing freshness + role-x hooks). Downstream installs running `bstack repair` (≥ 0.2.3) pick it up idempotently.

### Behavior change: `auto_upgrade` defaults to `true`

This is the silently-different default the bump to 0.3.0 captures. To opt out:

```bash
bstack config set auto_upgrade false   # persistent
# or
BSTACK_AUTO_UPGRADE=0                  # per-session env override
```

### Safety constraints

- **Git installs only.** Vendored installs (no `.git`) get an informational message — no auto-write. The destructive `mv + clone` upgrade path requires user confirmation through `/bstack-upgrade`.
- **`git stash push -u`** preserves any uncommitted local edits to the skill dir. They land in the stash; the auto-upgrade log records the stash message.
- **Backgrounded.** The fetch + reset runs detached so SessionStart's 10s timeout is never the bottleneck. The hook itself only does the cached check + spawn.
- **Cache TTL preserved.** `bstack-update-check` caches `UPGRADE_AVAILABLE` results for 12h, so the hook only does network work at most ~twice/day.

### Migration

Existing installs upgrading to 0.3.0 need the new SessionStart hook wired into their `.claude/settings.json`. Two paths:

1. **Automatic** (recommended) — run `bstack repair` once after upgrading. The merge logic from 0.2.3 picks up the new snippet entry idempotently.
2. **Manual** — run `bstack bootstrap` to re-scaffold from snippet (idempotent, never overwrites).

For installs that *do not want* auto-upgrade as the default, run `bstack config set auto_upgrade false` before upgrading to 0.3.0 (or immediately after — the hook honors the config from its first invocation).

## 0.2.3 — 2026-05-18

### `bstack repair` merges missing hooks (chicken-and-egg fix)

Closes the upgrade gap where a new hook shipped in `assets/templates/settings.json.snippet` would not reach existing installs unless they manually re-ran `bstack bootstrap`. Now `bstack repair` idempotently merges any missing hook entries from the snippet into the user's `.claude/settings.json`. Existing entries are never overwritten or reordered.

- **CHANGED** `scripts/repair.sh` — new `merge_hooks_into_settings` function (Python-driven, mirrors `bootstrap.sh`'s merge logic). Runs unconditionally on every `bstack repair` invocation, *before* doctor's "fully bstack-compliant" early-exit, so a compliant workspace still picks up newly-templated hooks. Silent when everything is in sync. Respects `--dry-run` and `--apply-all`. If `.claude/settings.json` is absent it scaffolds from snippet (replacing the previous "suggest re-running bootstrap" placeholder).
- **NEW** `tests/repair-merge-hooks.test.sh` — 5 fixture-based tests: (1) missing template hook is added, (2) existing user customization preserved, (3) re-running on synced settings is a no-op, (4) absent settings.json is scaffolded, (5) `--dry-run` reports without writing.
- **CHANGED** `.github/workflows/ci.yml` — new `tests` job runs every `tests/*.test.sh` on every PR. Also adds `SC2034` to the shellcheck exclude list (didn't land in 0.2.2's squash due to merge timing; CI would otherwise re-fail on pre-existing unused-vars in `scripts/doctor.sh` and `scripts/statusline-command.sh`).

### Why this is a 0.2.3 (patch) and not 0.3.0

The behavior change is additive — `bstack repair` was already part of the workspace lifecycle. Existing scripted callers (`bstack repair --apply-all` in CI flows) see no breaking change; they just get a more thorough run. The merge function is idempotent, so re-running is safe.

### Unblocks

This is the **prerequisite for 0.3.0** (SessionStart auto-upgrade hook). Without it, the new SessionStart entry shipped in 0.3.0's `settings.json.snippet` wouldn't propagate to existing installs without manual `bstack bootstrap`. With it: `bstack repair` is enough.

## 0.2.2 — 2026-05-18

### Release infrastructure

First formal release with proper OSS tooling. Establishes the foundation that 0.2.3 (`bstack repair` merges hooks) and 0.3.0 (SessionStart auto-upgrade) build on.

- **NEW** `bin/bstack` — top-level CLI dispatcher. Subcommands: `doctor`, `validate`, `repair`, `bootstrap`, `onboard`, `revamp`, `upgrade`, `config`, `update-check`, `wave`, `release tag`, `version`. Existing sub-binaries (`bstack-config`, `bstack-update-check`, `bstack-wave`) remain callable directly — the dispatcher is additive. `bstack release tag` is a maintainer helper that validates the tree, tags `vX.Y.Z`, pushes the tag, and creates the GitHub Release with the matching CHANGELOG section as notes.
- **NEW** `CONTRIBUTING.md` — contribution guide: branch/PR shape, Conventional Commits, primitive-promotion rule, local validation steps.
- **NEW** `RELEASE.md` — semver policy (pre-1.0: minor = potentially breaking), release checklist, retroactive-tag history, cadence guidance, update-check transport docs.
- **NEW** `.github/workflows/ci.yml` — shellcheck on `scripts/*.sh` and `bin/*`, JSON validation for `assets/templates/*.snippet`, `bstack doctor --quiet` on templated fixtures.
- **NEW** `.github/workflows/validate-release.yml` — PR check: if `VERSION` changed, `CHANGELOG.md` must have a matching `## X.Y.Z` section and the version must monotonically increase.
- **CHANGED** `bin/bstack-update-check` — primary source is now the GitHub Releases API (`/repos/broomva/bstack/releases/latest`), with raw `VERSION` on `main` as fallback. **This means dev-branch VERSION bumps no longer leak to downstream installs as "available upgrades"** — only tagged releases do. Two new env vars: `BSTACK_RELEASES_URL` (primary), `BSTACK_REMOTE_URL` (fallback, unchanged behavior).
- **HISTORY** `v0.2.0` and `v0.2.1` tags + GitHub Releases created retroactively on 2026-05-18 to give the update-check transport a stable anchor.

### Migration

None required. Existing installs continue to work — the API-first transport falls back to the raw `VERSION` URL on any failure, so behavior degrades gracefully.

## 0.2.1 — 2026-05-16

### Drop legacy fallback shims from the 0.2.0 renumber

The legacy env vars (`BROOMVA_P8_HOME`, `BROOMVA_P9_JANITOR_HOME`,
`BROOMVA_P8_THRESHOLD_DAYS`) and config-dir fallbacks (`~/.config/broomva/p8/`,
`~/.config/broomva/p9-janitor/`) that 0.2.0 added "for in-place upgrades" are
removed. The canonical paths (`p7/`, `p8-janitor/`) and env vars
(`BROOMVA_P7_HOME`, `BROOMVA_P8_JANITOR_HOME`, `BROOMVA_P7_THRESHOLD_DAYS`) are
the only paths/vars the scripts honor. The legacy-callout prose is stripped
from every governance and substrate document.

**Migration for users upgrading from < 0.2.1**: one-time `mv` of any existing
state into the canonical location:

```bash
[ -d ~/.config/broomva/p8 ] && mv ~/.config/broomva/p8 ~/.config/broomva/p7
[ -d ~/.config/broomva/p9-janitor ] && mv ~/.config/broomva/p9-janitor ~/.config/broomva/p8-janitor
```

After migration: the freshness stamp + janitor `protected.txt` are read from
the canonical paths. No shims in the codebase.

## 0.2.0 — 2026-05-16

### Primitive renumber: Wait moves back to P9 (skill-name↔primitive-number alignment)

The productive-wait primitive (`broomva/p9` skill) is now **P9 (Wait)** again,
matching the skill repo name. Freshness moves to **P7**, Janitor moves to **P8**.

| Before | After |
|---|---|
| P7 = Wait (`broomva/p9` skill — historical name) | P7 = Skill Freshness |
| P8 = Skill Freshness | P8 = Branch + Worktree Janitor |
| P9 = Branch + Worktree Janitor | P9 = Wait (`broomva/p9` skill — name matches number) |

**Rationale**: the interim P8-Freshness / P9-Janitor numbering broke the Name (Pn)
recall key for Wait — the `broomva/p9` skill name no longer matched any primitive
number, producing the exact "numeric soup" failure mode the naming rule (added
in 0.1.x) was designed to prevent. Memory feedback file `feedback_p9_reflexive.md`
became ambiguous (was it about the *skill* or the *primitive number*?). The
2026-05-16 renumber restores alignment so Wait = P9 = `broomva/p9` — primitive
number, primitive name, and skill repo name all agree.

**Migration**: 0.2.0 shipped with legacy fallbacks for in-place upgrades from
the interim numbering. **0.2.1 removes those fallbacks** — see the 0.2.1 entry
above for the one-time `mv` users on the interim numbering should run.

### Naming convention rule propagated to bstack-loaded surfaces

The "use `Name (Pn)` form in agent prose, never bare `Pn`" rule (already in
workspace CLAUDE.md + AGENTS.md) is now restated in `SKILL.md` (naming-convention
subsection after the primitives table) and `references/primitives.md` (top of
file, before TOC). When `/bstack` fires and agents load these surfaces, the rule
is visible at the entry point — closing the gap where agents reverted to bare
`Pn` because the rule was buried only in workspace governance files.

### Doctor extensions

- **New Section 9 — Naming convention propagation**: `scripts/doctor.sh` now lints
  that CLAUDE.md + AGENTS.md contain (a) the `Name (Pn)` naming rule in prose,
  and (b) a **Short-name index** line with exactly 20 entries. Closes the
  silent-drift failure mode where governance edits could leave the index
  mismatched with the primitive count.
- **Primitive-number checks updated**: Section 3 (AGENTS.md primitive sections),
  Section 4 (reflexive trigger rules), Section 6 (hook wiring labels), and
  Section 7 (script paths + labels) all reflect the new canonical ordering.

## 0.1.0

- Initial versioned release with auto-update mechanism
- Added `bin/bstack-update-check` — periodic version check with caching, snooze, and auto-upgrade support
- Added `bin/bstack-config` — read/write `~/.bstack/config.yaml` for persistent preferences
- Added `bstack-upgrade/SKILL.md` — inline upgrade flow with 4 user options
- Preamble now checks for updates before running skill detection
- 27 skills across 7 layers: Foundation, Memory, Orchestration, Research, Design, Platform, Strategy
