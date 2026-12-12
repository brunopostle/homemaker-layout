# homemaker-layout: beads context

This replaces bd's default workflow text (`.beads/PRIME.md`), so the
session-start hook stays small enough to arrive whole. The rules are in
CLAUDE.md, which is loaded in full; nothing here overrides it.

- **Tracking**: bd for all work (`bd ready`, `bd show <id>`,
  `bd update <id> --claim`, `bd close <id> --reason=...`). No TodoWrite or
  markdown TODOs. `bd update --notes` REPLACES notes: use `--append-notes`.
- **Before committing issue changes**: `bd export -o .beads/issues.jsonl`.
- **Session close** is CLAUDE.md's *Session Completion*: commit, `git pull
  --rebase`, `bd dolt push`, `git push`. Git authority is `team-maintainer`
  (`.beads/config.yaml`): committing and pushing are routine here.
- **Never**: `bd edit` (opens an editor), `bd doctor` (unsupported in embedded
  mode), `bd setup claude` (rewrites CLAUDE.md and the hooks).
- **Memories** below are the project's working rules, kept to a handful of
  keys (`00-start-here` explains how). Update a key in place with
  `bd remember --key <key> "..."`; do not add state or handoffs.
