# claude-skill-library

One Claude skill, `skill-library`, that stands in for every skill linked from
[go.nicksaraev.com/resources](https://go.nicksaraev.com/resources): **13,536 SKILL.md files from 426 GitHub repos**,
each checked, pinned to a commit, risk-scanned, sorted into 15 teams and de-duplicated, plus your own skills in
`personal/`.

Only this one skill is installed, so a new session starts light. Any other skill is downloaded the moment a task
needs it, and when nothing fits, Claude writes a new skill and saves it here.

## Install

| Where | How |
|---|---|
| **Claude app and cloud Claude Code sessions** | Upload `skill-library.zip` at claude.ai → Customize → Skills → Upload skill. It syncs into every session, like your `reverse-engineer-teardown` skill. Rebuild the zip with `python3 install/make_zip.py`. |
| **Windows PC** | `powershell -ExecutionPolicy Bypass -File install\install-windows.ps1` (dry run), then add `-Apply`. Clones this repo to `~\.claude\claude-skill-library`, links `~\.claude\skills\skill-library`, keeps your switched-off skills that the library can't supply in `personal/`, then sends the switched-off skills and their `skill-bak` backups to the Recycle Bin. |
| **Mac / Linux** | `git clone https://github.com/rohcol46-dev/claude-skill-library ~/.claude/claude-skill-library && ln -s ~/.claude/claude-skill-library/skills/skill-library ~/.claude/skills/skill-library` |

Needs Python 3.8+ and git.

## Use

Ask for the task as usual; Claude reaches for `skill-library` when a specialized skill would help. To be explicit:
"use skill-library to find a skill for …". The CLI next to SKILL.md:

```
python3 lib.py teams                      # 15 teams with counts
python3 lib.py top video                  # best verified skills in a team
python3 lib.py search remotion captions --team video
python3 lib.py load remotion-captions     # download at the pinned commit, print SKILL.md
python3 lib.py new tamil-reel-scripts --description "... Use when ..."   # create a missing skill
python3 lib.py check personal/tamil-reel-scripts
python3 lib.py sync                       # newest index
```

## How the problems are handled

- **Context overflow** — only one skill description loads per session; everything else is fetched on demand.
- **Duplicate names (1,614 names, 4,365 copies)** — every copy has a unique id `owner/repo:folder`. Each name has
  one main copy, picked by: passes checks, no risk flags, official source, featured on the page, dedicated pack
  over aggregator lists, most recent. A plain name loads the main copy; `name@owner/repo` or the id loads another.
- **Cloud containers are thrown away** — the skill syncs from your claude.ai account into every session, and this
  repo is the durable store for the index and for `personal/` skills.
- **Broken or unsafe skills** — 12,171 of 13,536 pass the checks. Skills with missing bundled files are marked
  `BROKEN`; 203 matching risk patterns (curl-pipe-to-shell, prompt-injection wording, hidden Unicode, secret
  exfiltration, permission bypass) are `FLAGGED`, and `load` re-scans the downloaded folder and stops on the
  dangerous ones until you agree.
- **New skills every day** — a scheduled task re-checks the page daily, rebuilds the index incrementally and
  commits it here.

## Layout

```
skills/skill-library/   the skill: SKILL.md, TEAMS.md, lib.py, core.py, build_index.py, data/index.json.gz
personal/               your own skills (also searchable and loadable)
install/                install-windows.ps1, make_zip.py
```
