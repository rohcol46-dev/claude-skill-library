#!/usr/bin/env python3
"""skill-library: find, load and create skills on demand.

  lib.py teams                          teams with counts and examples
  lib.py top <team> [-n 15]             best verified skills in one team
  lib.py search <words> [--team T] [-n 10] [--all]
  lib.py show <skill>                   details, other copies, source post
  lib.py load <skill> [--force]         fetch at its pinned commit and print SKILL.md
  lib.py new <name> --description "..." [--team T]
  lib.py check <SKILL.md or folder>     validate a skill
  lib.py personal                       your own skills
  lib.py block|unblock <skill>          hide / unhide a skill everywhere
  lib.py sync [--rebuild]               get the newest index
  lib.py stats

<skill> is a name (its main copy), name@owner/repo, or a full id owner/repo:dir.
"""
import argparse
import datetime as dt
import gzip
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import core  # noqa: E402

LIBRARY_REPO = os.environ.get("SKILL_LIBRARY_REPO", "https://github.com/rohcol46-dev/claude-skill-library")
CACHE = Path(os.environ.get("SKILL_LIBRARY_CACHE") or Path.home() / ".cache" / "skill-library")
GIT = ["git", "-c", "core.longpaths=true", "-c", "core.autocrlf=false", "-c", "advice.detachedHead=false"]
ENV = dict(os.environ, GIT_TERMINAL_PROMPT="0", GIT_LFS_SKIP_SMUDGE="1")
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass


def die(msg, code=1):
    print(msg, file=sys.stderr)
    sys.exit(code)


def run_git(args, cwd=None, timeout=600):
    try:
        return subprocess.run(GIT + args, cwd=cwd, capture_output=True, text=True, timeout=timeout, env=ENV)
    except FileNotFoundError:
        die("git is not installed or not on PATH; install git and retry.")
    except subprocess.TimeoutExpired:
        return subprocess.CompletedProcess(args, 124, "", "timed out")


# --------------------------------------------------------------------------- data
def repo_root():
    """The claude-skill-library checkout this skill lives in, if any."""
    cwd = Path.cwd()
    cands = [HERE.parent.parent, Path.home() / ".claude" / "claude-skill-library", cwd,
             cwd / "claude-skill-library", cwd.parent / "claude-skill-library"]
    if os.environ.get("SKILL_LIBRARY_REPO_DIR"):
        cands.insert(0, Path(os.environ["SKILL_LIBRARY_REPO_DIR"]).expanduser())
    for p in cands:
        if (p / ".git").exists() and (p / "skills" / "skill-library").is_dir():
            return p
    return None


def load_index():
    best = None
    for p in (HERE / "data" / "index.json.gz", CACHE / "index.json.gz"):
        if not p.exists():
            continue
        try:
            with gzip.open(p, "rt", encoding="utf-8") as fh:
                d = json.load(fh)
        except Exception:
            continue
        if best is None or d.get("generated", "") > best.get("generated", ""):
            best = d
    if best is None:
        die("No index found. Run: lib.py sync   (or lib.py sync --rebuild to build one from the page)")
    for s in best["skills"]:
        s.setdefault("note", best["repos"].get(s["repo"], {}).get("note", ""))
    return best


def personal_dirs():
    dirs = []
    if os.environ.get("SKILL_LIBRARY_PERSONAL"):
        dirs.append(Path(os.environ["SKILL_LIBRARY_PERSONAL"]).expanduser())
    root = repo_root()
    if root:
        dirs.append(root / "personal")
    dirs.append(Path.home() / ".claude" / "skill-library-personal")
    seen, out = set(), []
    for d in dirs:
        k = str(d.resolve()) if d.exists() else str(d)
        if k not in seen:
            seen.add(k)
            out.append(d)
    return out


def personal_skills():
    out, seen = [], set()
    for base in personal_dirs():
        if not base.is_dir():
            continue
        for sm in sorted(base.rglob("SKILL.md")):
            text = sm.read_text(encoding="utf-8", errors="replace")
            v = core.validate(text, sm.parent.name, None)
            name = v["name"] or sm.parent.name
            if name in seen:
                continue
            seen.add(name)
            out.append({"id": "personal:" + name, "name": name, "description": v["description"],
                        "team": core.classify(name, v["description"]), "ok": v["ok"], "errors": v["errors"],
                        "risks": sorted(v["risks"]), "path": str(sm.parent), "kind": "personal",
                        "canonical": True, "official": False, "featured": False, "repo": "personal", "note": "",
                        "alts": 0, "score": 200})
    return out


def blocklist_paths():
    root = repo_root()
    paths = [Path.home() / ".claude" / "skill-library-blocklist.json"]
    if root:
        paths.insert(0, root / "personal" / "blocklist.json")
    return paths


def blocked():
    out = set()
    for p in blocklist_paths():
        try:
            out |= set(json.loads(p.read_text(encoding="utf-8")))
        except Exception:
            pass
    return out


# --------------------------------------------------------------------------- lookup
def status(s):
    if s.get("kind") == "personal":
        return "PERSONAL" if s["ok"] else "PERSONAL-NEEDS-FIX"
    if s["risks"]:
        return "FLAGGED"
    return "VERIFIED" if s["ok"] else "BROKEN"


def resolve(ref, idx, pers):
    ref = ref.strip()
    low = ref.lower()
    for p in pers:
        if low in (p["name"].lower(), p["id"].lower()):
            return p
    skills = idx["skills"]
    if ":" in ref and "/" in ref.split(":", 1)[0]:
        repo, d = ref.split(":", 1)
        for s in skills:
            if s["repo"] == repo.lower() and s["dir"] == d:
                return s
        return None
    if "@" in ref:
        name, repo = ref.split("@", 1)
        c = [s for s in skills if s["name"].lower() == name.lower() and s["repo"] == repo.lower()]
        return max(c, key=lambda s: s["score"]) if c else None
    c = [s for s in skills if s["name"].lower() == low]
    if not c:
        c = [s for s in skills if s["dir"].lower().rstrip("/").split("/")[-1] == low]
    if not c:
        return None
    main = next((s for s in c if s.get("canonical")), max(c, key=lambda s: s["score"]))
    if not main["ok"] or main["risks"]:
        better = [s for s in c if s["ok"] and not s["risks"]]
        if better:
            return max(better, key=lambda s: s["score"])
    return main


def pool(idx, pers, include_all=False, team=None):
    bl = blocked()
    out = []
    for s in pers + idx["skills"]:
        if s["id"] in bl or s["name"] in bl:
            continue
        if team and s["team"] != team:
            continue
        if not include_all and (not s.get("canonical") or s.get("kind") == "fixture" or
                                (not s["ok"] and s.get("kind") != "personal")):
            continue
        s["boost"] = ((2 if s["ok"] else 0) + (0.5 if s.get("official") else 0) + (1 if s.get("featured") else 0)
                      + (0.5 if s.get("kind") == "pack" else 0) - (2 if s["risks"] else 0)
                      + (3 if s.get("kind") == "personal" else 0))
        out.append(s)
    return out


def line(i, s):
    tags = [status(s)] + (["official"] if s.get("official") else []) + (["featured"] if s.get("featured") else [])
    alts = f"   (+{s['alts']} other copies)" if s.get("alts") else ""
    desc = (s["description"] or "(no description)")[:180]
    return f"{i:>2}. {s['name']}  [{s['team']}] {' '.join(tags)}\n    {desc}\n    id: {s['id']}{alts}"


# --------------------------------------------------------------------------- commands
def cmd_teams(a):
    idx, pers = load_index(), personal_skills()
    rows = {}
    for s in sorted(pers + idx["skills"], key=lambda s: (-(s.get("kind") == "personal"), -s.get("pick", 0))):
        r = rows.setdefault(s["team"], [0, 0, []])
        r[0] += 1
        if s.get("canonical") and s["ok"] and not s["risks"] and s.get("kind") != "fixture":
            r[1] += 1
            if len(r[2]) < 4 and (s.get("kind") in ("pack", "personal")) and s["name"] not in r[2]:
                r[2].append(s["name"])
    print(f"Index {idx['generated'][:10]} · {len(idx['skills']):,} skills · {len(pers)} personal\n")
    for k, title, blurb, _ in core.TEAMS + [core.MISC + ("",)]:
        n, ok, ex = rows.get(k, [0, 0, []])
        print(f"{k:<10} {title:<32} {n:>6,} skills  {ok:>5,} verified   e.g. {', '.join(ex)}")
    print("\nNext: lib.py top <team>  or  lib.py search <words> --team <team>")


def cmd_top(a):
    idx, pers = load_index(), personal_skills()
    team = core.team_key(a.team) or die(f"Unknown team '{a.team}'. Run: lib.py teams")
    p = [s for s in pool(idx, pers, team=team) if s["ok"] and not s["risks"]]
    p.sort(key=lambda s: (-(s.get("kind") == "personal"), -(s.get("kind") == "pack"), -s.get("pick", 0), s["name"]))
    print(f"Top {core.TEAM_TITLES[team]} skills:\n")
    for i, s in enumerate(p[: a.n], 1):
        print(line(i, s))


def cmd_search(a):
    idx, pers = load_index(), personal_skills()
    team = None
    if a.team:
        team = core.team_key(a.team) or die(f"Unknown team '{a.team}'. Run: lib.py teams")
    q = " ".join(a.words)
    res = core.search(pool(idx, pers, a.all, team), q, a.n)
    if len(res) < 3 and not a.all:
        extra = [s for s in core.search(pool(idx, pers, True, team), q, a.n) if s not in res]
        res += extra[: a.n - len(res)]
    if not res:
        print(f"No skill matches '{q}'" + (f" in team {team}" if team else "") +
              ". Try other words or --all; if nothing fits, create one with: lib.py new <name> --description ...")
        return
    print(f"Results for '{q}'" + (f" in {core.TEAM_TITLES[team]}" if team else "") + ":\n")
    for i, s in enumerate(res, 1):
        print(line(i, s))
    print("\nNext: lib.py load <id>   (VERIFIED first; FLAGGED/BROKEN need care)")


def cmd_show(a):
    idx, pers = load_index(), personal_skills()
    s = resolve(a.skill, idx, pers) or die(f"No skill '{a.skill}'. Try: lib.py search {a.skill}")
    print(line(0, s).split("\n", 1)[0][4:])
    print(f"description: {s['description']}")
    if s.get("kind") == "personal":
        print(f"folder: {s['path']}")
    else:
        r = idx["repos"].get(s["repo"], {})
        print(f"source: https://github.com/{s['repo']}/tree/{r.get('sha', 'HEAD')}/{'' if s['dir'] == '.' else s['dir']}")
        print(f"commit: {r.get('sha', '?')[:12]} ({r.get('date', '?')})  license file: {r.get('license') or 'none'}")
        print(f"from the page: {r.get('note', '')}")
        for p in r.get("posts", [])[:2]:
            print(f"  post {p.get('date')}: {p.get('title')}")
    print(f"checks: {'passed' if s['ok'] else '; '.join(s.get('errors', []))}")
    if s.get("warnings"):
        print(f"warnings: {'; '.join(s['warnings'])}")
    if s["risks"]:
        print(f"risk flags: {', '.join(s['risks'])}  (read before use)")
    others = sorted((x for x in idx["skills"] if x["name"].lower() == s["name"].lower() and x is not s),
                    key=lambda x: -x["score"])
    if others:
        print(f"\nother copies ({len(others)}):")
        for x in others[:10]:
            print(f"  {status(x):<9} {x['id']}")


def cache_dir(s, sha):
    slug = re.sub(r"[^A-Za-z0-9._-]+", "_", "root" if s["dir"] == "." else s["dir"])[-80:]
    return CACHE / "skills" / s["repo"].replace("/", "__") / f"{slug}@{(sha or 'HEAD')[:10]}"


def fetch(s, sha, refresh=False):
    dest = cache_dir(s, sha)
    if (dest / "SKILL.md").exists() and not refresh:
        return dest, "cached", sha
    tmp = Path(tempfile.mkdtemp(prefix="skl-"))
    try:
        url = "https://github.com/" + s["repo"]
        for args in (["init", "-q"], ["remote", "add", "origin", url]):
            run_git(args, cwd=tmp)
        if s["dir"] != ".":
            run_git(["sparse-checkout", "set", "--cone", "--", s["dir"]], cwd=tmp)
        used = sha
        p = run_git(["fetch", "-q", "--depth", "1", "--filter=blob:none", "origin", sha or "HEAD"], cwd=tmp)
        if p.returncode:
            used = None
            p = run_git(["fetch", "-q", "--depth", "1", "--filter=blob:none", "origin", "HEAD"], cwd=tmp)
            if p.returncode:
                die(f"Could not download {url}: {p.stderr.strip()[:300]}")
        p = run_git(["checkout", "-q", "FETCH_HEAD"], cwd=tmp, timeout=1200)
        src = tmp if s["dir"] == "." else tmp / s["dir"]
        if not (src / "SKILL.md").exists():
            die(f"SKILL.md not found in {url} at {s['dir']} ({p.stderr.strip()[:200]})")
        if used is None:
            used = run_git(["rev-parse", "HEAD"], cwd=tmp).stdout.strip()
            dest = cache_dir(s, used)
        if dest.exists():
            shutil.rmtree(dest, ignore_errors=True)
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(src, dest, ignore=shutil.ignore_patterns(".git"), symlinks=False,
                        ignore_dangling_symlinks=True)
        (dest / ".skill-library.json").write_text(json.dumps(
            {"id": s["id"], "repo": s["repo"], "dir": s["dir"], "commit": used,
             "fetched": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")}), encoding="utf-8")
        return dest, ("downloaded" if used == sha else "downloaded latest (pinned commit no longer exists)"), used
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def deep_scan(folder):
    found = {}
    for f in sorted(folder.rglob("*")):
        if not f.is_file() or f.name == ".skill-library.json" or f.stat().st_size > 1_000_000:
            continue
        try:
            text = f.read_text(encoding="utf-8")
        except Exception:
            continue
        flags = core.risk_flags(text)
        if flags:
            found[str(f.relative_to(folder)).replace("\\", "/")] = flags
    return found


def cmd_load(a):
    idx, pers = load_index(), personal_skills()
    s = resolve(a.skill, idx, pers) or die(f"No skill '{a.skill}'. Try: lib.py search {a.skill}")
    if (s["id"] in blocked() or s["name"] in blocked()) and not a.force:
        die(f"'{s['name']}' is on your blocklist. Unblock it first (lib.py unblock {s['id']}) or use --force.", 3)
    if s.get("kind") == "personal":
        folder, how, sha = Path(s["path"]), "personal", None
    else:
        sha = idx["repos"].get(s["repo"], {}).get("sha")
        folder, how, sha = fetch(s, sha, a.refresh)
    text = core.normalize((folder / "SKILL.md").read_text(encoding="utf-8", errors="replace"))
    files = sorted(str(f.relative_to(folder)).replace("\\", "/") for f in folder.rglob("*")
                   if f.is_file() and f.name != ".skill-library.json")
    v = core.validate(text, "", set(files))
    scan = deep_scan(folder)
    blocking = {f: {k: l for k, l in fl.items() if k in core.BLOCKING_RISKS} for f, fl in scan.items()}
    blocking = {f: fl for f, fl in blocking.items() if fl}
    if blocking and not a.force:
        print(f"STOP: '{s['name']}' ({s['id']}) contains content that can steer Claude or touch secrets:")
        for f, fl in blocking.items():
            for k, l in fl.items():
                print(f"  {f}: [{k}] {l}")
        print("\nShow these lines to the user. Load it only if they agree: lib.py load " + s["id"] + " --force")
        sys.exit(3)
    print(f"=== skill: {s['name']}  ({s['id']})")
    if s.get("kind") != "personal":
        print(f"source : https://github.com/{s['repo']}/tree/{sha}/{'' if s['dir'] == '.' else s['dir']}  [{how}]")
    print(f"folder : {folder}")
    print("status : " + ("verified" if v["ok"] else "problems: " + "; ".join(v["errors"])) +
          (f"  | content changed since indexed" if s.get("hash") and v["hash"] != s["hash"] else ""))
    notes = {f: fl for f, fl in scan.items() if f not in blocking}
    for f, fl in list(notes.items())[:8]:
        for k, l in fl.items():
            print(f"note   : {f} [{k}] {l[:140]}")
    shown = [f for f in files if f != "SKILL.md"]
    print(f"files  : SKILL.md" + (", " + ", ".join(shown[:25]) if shown else "") +
          (f" ... (+{len(shown) - 25})" if len(shown) > 25 else ""))
    if a.path_only:
        return
    print("--- SKILL.md ---")
    print(text.rstrip())
    print("--- end of SKILL.md ---")
    print(f"Follow it now. Paths like scripts/x.py or references/y.md are inside: {folder}")


def cmd_new(a):
    name = a.name.strip().lower()
    name = re.sub(r"[^a-z0-9]+", "-", name).strip("-")
    if not core.NAME_RX.match(name) or len(name) > 64:
        die("Name must be lowercase words joined by hyphens (max 64 chars).")
    desc = " ".join(a.description.split())
    if not 20 <= len(desc) <= 1024:
        die("Description must say what the skill does and when to use it (20-1024 chars).")
    idx, pers = load_index(), personal_skills()
    clash = resolve(name, idx, pers)
    if clash and not a.anyway:
        die(f"A skill named '{name}' already exists ({clash['id']}, {status(clash)}). Load it, or pick another "
            f"name, or pass --anyway to make your own version.", 2)
    base = Path(a.dir).expanduser() if a.dir else personal_dirs()[0]
    folder = base / name
    if folder.exists():
        die(f"{folder} already exists.")
    team = core.team_key(a.team) if a.team else core.classify(name, desc)
    folder.mkdir(parents=True)
    title = name.replace("-", " ").title()
    (folder / "SKILL.md").write_text(f"""---
name: {name}
description: {desc}
metadata:
  team: {team}
  created: {dt.date.today().isoformat()}
  source: skill-library new
---

# {title}

## When to use
- TODO: the situations and requests this skill is for.

## Workflow
1. TODO: first step (be concrete: commands, files, checks).
2. TODO: next step.
3. TODO: how to verify the result.

## Rules and gotchas
- TODO: what to avoid, limits, required tools or keys.
""", encoding="utf-8")
    print(f"Created {folder / 'SKILL.md'}  (team: {team})")
    print("Next: replace every TODO with real instructions (keep it under 500 lines; put long reference text in "
          "references/*.md and helper code in scripts/), then run: lib.py check " + str(folder))
    root = repo_root()
    if root and str(folder).startswith(str(root)):
        print(f"Then save it for good: git -C \"{root}\" add personal/{name} && git -C \"{root}\" commit -m "
              f"\"Add {name} skill\" && git -C \"{root}\" push")
    else:
        print("This folder is not in the library repo. To keep it, copy it into the claude-skill-library repo's "
              "personal/ folder and push (see SKILL.md, 'Save it durably').")


def cmd_check(a):
    p = Path(a.path).expanduser().resolve()
    folder = p.parent if p.name == "SKILL.md" else p
    sm = folder / "SKILL.md"
    if not sm.exists():
        die(f"No SKILL.md at {folder}")
    files = {str(f.relative_to(folder)).replace("\\", "/") for f in folder.rglob("*") if f.is_file()}
    text = sm.read_text(encoding="utf-8", errors="replace")
    v = core.validate(text, "", files)
    todo = len(re.findall(r"\bTODO:", text))
    if todo:
        v["errors"].append(f"{todo} TODO placeholders left")
        v["ok"] = False
    print(f"{folder.name}: " + ("PASS" if v["ok"] else "FAIL"))
    for e in v["errors"]:
        print("  error:   " + e)
    for w in v["warnings"]:
        print("  warning: " + w)
    for k, l in v["risks"].items():
        print(f"  flag:    [{k}] {l}")
    sys.exit(0 if v["ok"] else 1)


def cmd_personal(a):
    pers = personal_skills()
    print("Personal skill folders: " + ", ".join(str(d) for d in personal_dirs()))
    if not pers:
        print("No personal skills yet.")
    for i, s in enumerate(pers, 1):
        print(line(i, s))


def cmd_block(a, add=True):
    idx, pers = load_index(), personal_skills()
    s = resolve(a.skill, idx, pers)
    key = s["id"] if s else a.skill
    path = blocklist_paths()[0]
    try:
        cur = set(json.loads(path.read_text(encoding="utf-8")))
    except Exception:
        cur = set()
    cur = (cur | {key}) if add else (cur - {key, a.skill})
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(sorted(cur), indent=1), encoding="utf-8")
    print(("Blocked " if add else "Unblocked ") + key + f"  (list: {path})")


def cmd_sync(a):
    root = repo_root()
    if a.rebuild:
        cur = max((p for p in (HERE / "data" / "index.json.gz", CACHE / "index.json.gz") if p.exists()),
                  key=lambda p: p.stat().st_mtime, default=None)
        CACHE.mkdir(parents=True, exist_ok=True)
        cmd = [sys.executable, str(HERE / "build_index.py"), "--out", str(CACHE / "index.json.gz")]
        if cur:
            cmd += ["--prev", str(cur)]
        print("Rebuilding the index from the page (a few minutes)...")
        sys.exit(subprocess.call(cmd))
    if root:
        p = run_git(["-C", str(root), "pull", "--ff-only", "-q"], timeout=300)
        print("Library repo updated." if p.returncode == 0 else "git pull failed: " + p.stderr.strip()[:300])
    else:
        tmp = Path(tempfile.mkdtemp(prefix="skl-sync-"))
        try:
            p = run_git(["clone", "-q", "--depth", "1", "--filter=blob:none", "--sparse", LIBRARY_REPO, str(tmp / "r")],
                        timeout=300)
            if p.returncode == 0:
                run_git(["sparse-checkout", "set", "skills/skill-library/data"], cwd=tmp / "r")
                src = tmp / "r" / "skills" / "skill-library" / "data" / "index.json.gz"
                if src.exists():
                    CACHE.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(src, CACHE / "index.json.gz")
                    print("Downloaded the newest index from " + LIBRARY_REPO)
            else:
                print("Could not reach " + LIBRARY_REPO + " (private repo). In a Claude Code cloud session, attach it "
                      "first with the add_repo tool (owner rohcol46-dev, repo claude-skill-library), then rerun sync. "
                      "Or rebuild locally: lib.py sync --rebuild")
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
    idx = load_index()
    print(f"Index in use: {idx['generated']} (page updated {idx.get('page_updated')})")


def cmd_covered(a):
    """For local skill folders: SAME (identical copy in the library, ignoring a disable-model-invocation
    line), NAME-ONLY (same name, different content) or UNIQUE (only exists locally). Tab-separated."""
    idx = load_index()
    by_hash, by_name = {}, {}
    for s in idx["skills"]:
        by_hash.setdefault(s["hash"], s)
        by_name.setdefault(s["name"].lower(), s)
    for p in a.paths:
        path = Path(p)
        sm = path / "SKILL.md" if path.is_dir() else path
        if not sm.is_file():
            print(f"{p}\tNO-SKILL")
            continue
        text = core.normalize(sm.read_text(encoding="utf-8", errors="replace"))
        stripped = re.sub(r"(?m)^disable-model-invocation:[ \t]*true[ \t]*\n", "", text)
        hit = by_hash.get(core.content_hash(text)) or by_hash.get(core.content_hash(stripped))
        if hit:
            print(f"{p}\tSAME\t{hit['id']}")
            continue
        meta = core.parse_frontmatter(text)[0] or {}
        name = meta.get("name") or (path.name if path.is_dir() else path.stem)
        other = by_name.get(name.lower())
        print(f"{p}\tNAME-ONLY\t{other['id']}" if other else f"{p}\tUNIQUE")


def cmd_stats(a):
    idx, pers = load_index(), personal_skills()
    st = idx["stats"]
    age = (dt.datetime.now(dt.timezone.utc) - dt.datetime.fromisoformat(idx["generated"])).days
    print(json.dumps(dict(st, unreachable=len(st.get("unreachable", [])), personal=len(pers),
                          index_generated=idx["generated"], index_age_days=age,
                          page_updated=idx.get("page_updated"), repo_checkout=str(repo_root() or "none"),
                          cache=str(CACHE)), indent=1))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("teams").set_defaults(f=cmd_teams)
    p = sub.add_parser("top"); p.add_argument("team"); p.add_argument("-n", type=int, default=15); p.set_defaults(f=cmd_top)
    p = sub.add_parser("search"); p.add_argument("words", nargs="+"); p.add_argument("--team")
    p.add_argument("-n", type=int, default=10); p.add_argument("--all", action="store_true"); p.set_defaults(f=cmd_search)
    p = sub.add_parser("show"); p.add_argument("skill"); p.set_defaults(f=cmd_show)
    p = sub.add_parser("load"); p.add_argument("skill"); p.add_argument("--force", action="store_true")
    p.add_argument("--refresh", action="store_true"); p.add_argument("--path-only", action="store_true")
    p.set_defaults(f=cmd_load)
    p = sub.add_parser("new"); p.add_argument("name"); p.add_argument("--description", required=True)
    p.add_argument("--team"); p.add_argument("--dir"); p.add_argument("--anyway", action="store_true")
    p.set_defaults(f=cmd_new)
    p = sub.add_parser("check"); p.add_argument("path"); p.set_defaults(f=cmd_check)
    sub.add_parser("personal").set_defaults(f=cmd_personal)
    p = sub.add_parser("block"); p.add_argument("skill"); p.set_defaults(f=lambda a: cmd_block(a, True))
    p = sub.add_parser("unblock"); p.add_argument("skill"); p.set_defaults(f=lambda a: cmd_block(a, False))
    p = sub.add_parser("sync"); p.add_argument("--rebuild", action="store_true"); p.set_defaults(f=cmd_sync)
    sub.add_parser("stats").set_defaults(f=cmd_stats)
    p = sub.add_parser("covered"); p.add_argument("paths", nargs="+"); p.set_defaults(f=cmd_covered)
    a = ap.parse_args()
    a.f(a)


if __name__ == "__main__":
    main()
