# Changelog

All notable changes to this project are documented here.
Format inspired by [Keep a Changelog](https://keepachangelog.com) ; project uses semver.

## [Unreleased]

### Fixed
- Python 3.10 : every command failed on import
- `state.json` is written atomically ; an unreadable file is moved aside with a warning
- `fork` / `resume` print a command that can be pasted as is, whatever the terminal width
- `merge` prints the summary verbatim (brackets were read as markup)
- `pause` : the checkpoint now reaches the resumed session, the script is quoted and private, and lives in `ctxbranch/pauses/`
- Slash-commands run in current Claude Code versions — refresh them with `ctxbranch install --force`
- Claude, scheduler and duplicate-name errors are reported without a traceback

### Added
- `ctxbranch fork -` builds the branch name from the intent and the time
- `ctxbranch init` detects the session when run from Claude Code (`! ctxbranch init`)

## [0.1.0] — 2026-04-21

### Added
- `ctxbranch init` — bootstrap a project with a `main` branch
- `ctxbranch fork <name> <intent> <description>` — fork current session
- `ctxbranch merge [branch]` — merge a branch back into its parent with an intent-driven summary
- `ctxbranch throw <branch>` — discard a branch
- `ctxbranch tree` — render the branch tree
- `ctxbranch resume <branch>` — emit `claude --resume` for a branch
- `ctxbranch clean` — GC thrown / old-merged branches
- `ctxbranch pause --until <time>` — checkpoint and schedule auto-resume via `at`
- `ctxbranch doctor` — health check
- `ctxbranch install` — deploy bundled slash-commands to `~/.claude/commands/`
- Strategies : `digression`, `hypothesis`, `ab`, `checkpoint`
- Slash-commands bundled : `/fork`, `/merge`, `/throw`, `/tree`, `/pause`
