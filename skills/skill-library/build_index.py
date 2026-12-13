#!/usr/bin/env python3
"""Rebuild the skill-library index from go.nicksaraev.com/resources.

Scans every GitHub repo the page links to, finds each SKILL.md, pins the commit,
validates it, flags risky content, sorts it into a team and picks one main copy
per skill name. Standard library + git only.

  python3 build_index.py                      # incremental rebuild of data/index.json.gz
  python3 build_index.py --out /tmp/idx.json.gz --full
"""
import argparse
import concurrent.futures as cf
import datetime as dt
import gzip
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import core  # noqa: E402

BUILDER_VERSION = 3
RESOURCES = "https://go.nicksaraev.com/resources.json"
OFFICIAL = set("""anthropics google google-gemini google-labs-code googleworkspace googlechrome google-deepmind
google-research googleapis googlecloudplatform google-ai-edge microsoft openai vercel vercel-labs cloudflare nvidia
nvidia-nemo nvidia-rtx huggingface firebase genkit-ai remotion-dev heygen-com posthog n8n-io epicgames
unity-technologies roblox github modelcontextprotocol chromedevtools obsidianmd xai-org stanfordnlp meta adobe
lottiefiles storybookjs tldraw penpot firecrawl browser-use upstash mem0ai langfuse promptfoo awslabs deepseek-ai
bytedance alibaba sakanaai crewaiinc trufflesecurity bitwarden tryghost calcom twentyhq resend pixijs babylonjs
shadcn-ui recharts motiondivision playwright-community supabase stripe""".split())
AGGREGATORS = {"composiohq/awesome-claude-skills", "davila7/claude-code-templates", "shubhamsaboo/awesome-llm-apps"}
FIXTURE_RX = re.compile(r"(?:^|/)(?:tests?|__tests__|fixtures?|testdata|test-data|e2e)(?:/|$)", re.I)
ENV = dict(os.environ, GIT_TERMINAL_PROMPT="0", GIT_LFS_SKIP_SMUDGE="1")


def log(*a):
    print(*a, file=sys.stderr, flush=True)


def http_get(url):
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "skill-library"}), timeout=60) as r:
            return r.read().decode("utf-8")
    except Exception:
        return subprocess.run(["curl", "-sSLf", "--max-time", "120", url], capture_output=True, text=True,
                              check=True).stdout


def git(args, cwd=None, timeout=300, retries=2):
    for attempt in range(retries + 1):
        try:
            p = subprocess.run(["git"] + args, cwd=cwd, capture_output=True, text=True, timeout=timeout, env=ENV)
        except subprocess.TimeoutExpired:
            p = subprocess.CompletedProcess(args, 124, "", "timed out")
        if p.returncode == 0 or attempt == retries:
            return p
        if not re.search(r"(?i)timed out|reset|disconnect|rpc failed|early eof|resolve|50[234]|unable to access",
                         p.stderr):
            return p
        time.sleep(3 * (attempt + 1))
    return p


# --------------------------------------------------------------------------- page
def read_page(url):
    data = json.loads(http_get(url))
    repos = {}
    for entry in data.get("entries", []):
        for item in entry.get("items", []):
            m = re.match(r"https?://github\.com/([\w.-]+)/([\w.-]+)(/(?:tree|blob)/[^/]+/(.+))?", item.get("url") or "")
            if not m:
                continue
            repo = (m.group(1) + "/" + re.sub(r"\.git$", "", m.group(2))).lower()
            r = repos.setdefault(repo, {"notes": [], "posts": [], "featured": set()})
            if item.get("note") and item["note"] not in r["notes"]:
                r["notes"].append(item["note"])
            r["posts"].append({"date": entry.get("date"), "title": (entry.get("title") or "")[:140]})
            if m.group(4):
                r["featured"].add(m.group(4).strip("/").lower())
    return data.get("updatedAt"), repos


# --------------------------------------------------------------------------- repo scan
def scan_repo(repo, info, prev_repo, work):
    url = "https://github.com/" + repo
    p = git(["ls-remote", url, "HEAD"], timeout=60)
    if p.returncode or not p.stdout.strip():
        return {"status": "unreachable"}, []
    sha = p.stdout.split()[0]
    if prev_repo and prev_repo.get("sha") == sha and prev_repo.get("v") == BUILDER_VERSION:
        return dict(prev_repo, reused=True), None  # caller keeps previous skills
    tmp = tempfile.mkdtemp(dir=work)
    try:
        rd = os.path.join(tmp, "r")
        p = git(["clone", "-q", "--depth", "1", "--filter=blob:none", "--no-checkout", url, rd], timeout=600)
        if p.returncode:
            return {"status": "clone-failed", "sha": sha}, []
        # plain ls-tree: asking for sizes (-l) would download every blob of a blobless clone
        files = set(git(["ls-tree", "-r", "--name-only", "HEAD"], cwd=rd, timeout=300).stdout.splitlines())
        date = git(["log", "-1", "--format=%cs"], cwd=rd).stdout.strip()
        lic = next((f for f in files if "/" not in f and re.match(r"(?i)(licen[cs]e|copying)", f)), "")
        plugin = any(f.endswith((".claude-plugin/plugin.json", ".claude-plugin/marketplace.json")) for f in files)
        skill_paths = sorted(f for f in files if f == "SKILL.md" or f.endswith("/SKILL.md"))
        rec = {"status": "ok", "sha": sha, "date": date, "license": lic, "plugin": plugin, "v": BUILDER_VERSION}
        if not skill_paths:
            return rec, []
        git(["sparse-checkout", "set", "--no-cone", "/**/SKILL.md", "/SKILL.md"], cwd=rd, timeout=120)
        co = git(["checkout", "-q", "HEAD"], cwd=rd, timeout=1200)
        if co.returncode:
            log("checkout failed", repo, co.stderr[:200])
        skills = []
        for sp in skill_paths:
            fp = os.path.join(rd, sp)
            sdir = os.path.dirname(sp)
            if not os.path.isfile(fp):
                continue
            with open(fp, encoding="utf-8", errors="replace") as fh:
                text = fh.read()
            v = core.validate(text, sdir, files)
            pre = "" if not sdir else sdir + "/"
            sub = [f for f in files if f.startswith(pre)]
            skills.append({
                "dir": sdir or ".", "name": v["name"] or repo.split("/")[1], "description": v["description"],
                "ok": v["ok"], "errors": v["errors"], "warnings": v["warnings"], "risks": sorted(v["risks"]),
                "lines": v["lines"], "hash": v["hash"], "files": len(sub),
            })
        return rec, skills
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


# --------------------------------------------------------------------------- assemble
def is_pack(repo, rec, notes):
    txt = " ".join(notes).lower()
    return bool(rec.get("plugin") or "skill" in repo or re.search(r"skill|plugin|claude code|agent skills", txt))


def finish(repos_meta, skills, page_repos):
    today = dt.date.today()
    for s in skills:
        r = repos_meta[s["repo"]]
        owner = s["repo"].split("/")[0]
        notes = page_repos.get(s["repo"], {}).get("notes", [])
        kind = "fixture" if FIXTURE_RX.search(s["dir"]) else ("pack" if is_pack(s["repo"], r, notes) else "product")
        s["kind"] = kind
        s["official"] = owner in OFFICIAL
        mega = r.get("skills", 0) >= 100
        s["team"] = core.classify(s["name"], s["description"], "" if mega else " ".join(notes[:2]))
        feat = page_repos.get(s["repo"], {}).get("featured") or r.get("featured", [])
        s["featured"] = any(s["dir"].lower() == f or s["dir"].lower().startswith(f + "/") for f in feat)
        try:
            age = (today - dt.date.fromisoformat(r.get("date") or "2000-01-01")).days
        except ValueError:
            age = 9999
        score = (100 if s["ok"] else 0) - (60 if s["risks"] else 0) + (30 if s["official"] else 0)
        score += {"pack": 20, "product": 5, "fixture": -80}[kind] - (15 if s["repo"] in AGGREGATORS else 0)
        score += 25 if s["featured"] else 0
        score += max(0.0, 10 - age / 30) - max(0, s["dir"].count("/") - 2) * 3
        s["score"] = round(score, 1)
        s["id"] = s["repo"] + ":" + s["dir"]
    # repo's main team and a "top pick" score (dedicated, focused, curated packs first)
    per_repo = {}
    for s in skills:
        per_repo.setdefault(s["repo"], []).append(s["team"])
    for repo, teams in per_repo.items():
        repos_meta[repo]["team"] = max(set(teams), key=teams.count)
    for s in skills:
        r = repos_meta[s["repo"]]
        n = r.get("skills", 0)
        s["pick"] = round(3 * (r["team"] == s["team"]) + 2 * (n < 60) + min(len(r.get("posts", [])), 3)
                          + 2 * s["featured"] + s["official"] - 3 * (n >= 100) + s["score"] / 100, 2)
    # identical content -> mirrors; same name -> one canonical, others are alternates
    by_hash, by_name = {}, {}
    for s in skills:
        by_hash.setdefault(s["hash"], []).append(s)
        by_name.setdefault(s["name"].lower(), []).append(s)
    for group in by_hash.values():
        for s in group:
            s["mirrors"] = len(group) - 1
    for group in by_name.values():
        group.sort(key=lambda s: (-s["score"], s["repo"], s["dir"]))
        group[0]["canonical"], group[0]["alt_of"] = True, None
        for s in group[1:]:
            s["canonical"], s["alt_of"] = False, group[0]["id"]
        for s in group:
            s["alts"] = len(group) - 1
    skills.sort(key=lambda s: (s["team"], s["name"].lower(), -s["score"]))


def render(index, skill_dir):
    """Write TEAMS.md and refresh the teams table inside SKILL.md."""
    skills = index["skills"]
    by_team = {}
    for s in skills:
        by_team.setdefault(s["team"], []).append(s)
    order = [k for k, *_ in core.TEAMS] + [core.MISC[0]]
    blurbs = {k: b for k, _, b, _ in core.TEAMS}
    blurbs[core.MISC[0]] = core.MISC[2]
    rows, md = [], ["# Teams", "", f"Generated {index['generated'][:10]} from {index['source']}.", ""]
    for k in order:
        group = by_team.get(k, [])
        good = [s for s in group if s["canonical"] and s["ok"] and not s["risks"] and s["kind"] != "fixture"]
        verified = len(good)
        good = [s for s in good if s["kind"] == "pack"] or good
        good.sort(key=lambda s: (-s["pick"], s["name"]))
        ex = ", ".join(dict.fromkeys(s["name"] for s in good[:5]))
        rows.append(f"| `{k}` | {core.TEAM_TITLES[k]} | {len(group):,} | {verified:,} | {ex} |")
        md += [f"## {core.TEAM_TITLES[k]} (`{k}`)", "", blurbs[k], "",
               f"{len(group):,} skills, {verified:,} verified main copies. Top picks:", ""]
        md += [f"- **{s['name']}** — {s['description'][:110]}  `{s['id']}`" for s in good[:20]]
        md.append("")
    (skill_dir / "TEAMS.md").write_text("\n".join(md), encoding="utf-8")
    table = ["| Team | Covers | Skills | Verified | Examples |", "|---|---|---|---|---|"] + rows
    sm = skill_dir / "SKILL.md"
    if sm.exists():
        txt = sm.read_text(encoding="utf-8")
        new = re.sub(r"(<!-- TEAMS:START -->\n).*?(\n<!-- TEAMS:END -->)",
                     lambda m: m.group(1) + "\n".join(table) + m.group(2), txt, flags=re.S)
        st = index["stats"]
        new = re.sub(r"(<!-- STATS:START -->).*?(<!-- STATS:END -->)",
                     lambda m: m.group(1) + f"{st['skills']:,} skills from {st['repos_with_skills']} repos "
                     f"({st['canonical_ok']:,} verified main copies), index of {index['generated'][:10]}" + m.group(2),
                     new, flags=re.S)
        if new != txt:
            sm.write_text(new, encoding="utf-8")


def load_index(path):
    try:
        with gzip.open(path, "rt", encoding="utf-8") as fh:
            return json.load(fh)
    except Exception:
        return None


def reclassify(path):
    index = load_index(path)
    page = {r: {"notes": [m.get("note", "")], "featured": m.get("featured", [])} for r, m in index["repos"].items()}
    finish(index["repos"], index["skills"], page)
    st = index["stats"]
    st["canonical"] = sum(s["canonical"] for s in index["skills"])
    st["canonical_ok"] = sum(s["canonical"] and s["ok"] and not s["risks"] for s in index["skills"])
    with gzip.open(path, "wt", encoding="utf-8") as fh:
        json.dump(index, fh, separators=(",", ":"))
    if path.resolve().parent == (HERE / "data").resolve():
        render(index, HERE)
    print("reclassified", len(index["skills"]), "skills")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--source", default=RESOURCES)
    ap.add_argument("--out", default=str(HERE / "data" / "index.json.gz"))
    ap.add_argument("--prev", help="previous index for incremental runs (default: --out)")
    ap.add_argument("--full", action="store_true", help="ignore the previous index")
    ap.add_argument("--workers", type=int, default=16)
    ap.add_argument("--limit", type=int, default=0, help="scan only the first N repos (testing)")
    ap.add_argument("--reclassify", action="store_true", help="re-sort teams/picks of --out offline, no network")
    args = ap.parse_args()
    if args.reclassify:
        return reclassify(Path(args.out))

    out = Path(args.out)
    prev = None if args.full else load_index(args.prev or out)
    prev_repos = (prev or {}).get("repos", {})
    prev_skills = {}
    for s in (prev or {}).get("skills", []):
        prev_skills.setdefault(s["repo"], []).append(s)

    updated, page_repos = read_page(args.source)
    names = sorted(page_repos)[: args.limit or None]
    log(f"page updated {updated}: {len(names)} GitHub repos")
    work = tempfile.mkdtemp(prefix="skill-index-")
    repos_meta, skills, done = {}, [], 0
    keep = ("dir", "name", "description", "ok", "errors", "warnings", "risks", "lines", "hash", "files")
    try:
        with cf.ThreadPoolExecutor(args.workers) as ex:
            futs = {ex.submit(scan_repo, r, page_repos[r], prev_repos.get(r), work): r for r in names}
            for fut in cf.as_completed(futs):
                repo = futs[fut]
                try:
                    rec, found = fut.result()
                except Exception as e:  # keep going; one bad repo must not stop the build
                    rec, found = {"status": "error: " + str(e)[:120]}, []
                if found is None:  # unchanged since last build
                    found = [{k: s[k] for k in keep if k in s} for s in prev_skills.get(repo, [])]
                    rec.pop("reused", None)
                info = page_repos[repo]
                rec.update({"note": (info["notes"] or [""])[0][:200], "posts": info["posts"][:3],
                            "featured": sorted(info["featured"]), "skills": len(found)})
                if rec.get("status") != "ok" and repo in prev_repos and prev_skills.get(repo):
                    # network hiccup: keep the last good copy instead of dropping the repo
                    rec = dict(prev_repos[repo], stale=True)
                    found = [{k: s[k] for k in keep if k in s} for s in prev_skills[repo]]
                repos_meta[repo] = rec
                for s in found:
                    s["repo"] = repo
                    skills.append(s)
                done += 1
                if done % 50 == 0:
                    log(f"  {done}/{len(names)} repos, {len(skills)} skills")
    finally:
        shutil.rmtree(work, ignore_errors=True)

    finish(repos_meta, skills, page_repos)
    with_skills = sum(1 for r in repos_meta.values() if r.get("skills"))
    stats = {
        "repos": len(repos_meta), "repos_with_skills": with_skills, "skills": len(skills),
        "ok": sum(s["ok"] for s in skills), "risky": sum(bool(s["risks"]) for s in skills),
        "canonical": sum(s["canonical"] for s in skills),
        "canonical_ok": sum(s["canonical"] and s["ok"] and not s["risks"] for s in skills),
        "unreachable": sorted(r for r, m in repos_meta.items() if m.get("status") != "ok"),
    }
    index = {"version": BUILDER_VERSION, "generated": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
             "source": args.source, "page_updated": updated, "stats": stats, "repos": repos_meta, "skills": skills}

    # what changed since the previous index
    old_ids = {s["id"]: s for s in (prev or {}).get("skills", [])}
    new_ids = {s["id"]: s for s in skills}
    changes = {
        "since": (prev or {}).get("generated"), "new_repos": sorted(set(repos_meta) - set(prev_repos)) if prev else [],
        "new_skills": sorted(i for i in new_ids if i not in old_ids) if prev else [],
        "removed_skills": sorted(i for i in old_ids if i not in new_ids) if prev else [],
        "changed_skills": sorted(i for i in new_ids if i in old_ids and new_ids[i]["hash"] != old_ids[i]["hash"]),
    }
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_suffix(".tmp")
    with gzip.open(tmp, "wt", encoding="utf-8") as fh:
        json.dump(index, fh, separators=(",", ":"))
    os.replace(tmp, out)
    (out.parent / "changes.json").write_text(json.dumps(changes, indent=1), encoding="utf-8")
    if out.resolve().parent == (HERE / "data").resolve():
        render(index, HERE)
    print(json.dumps({"stats": {k: v for k, v in stats.items() if k != "unreachable"},
                      "unreachable": len(stats["unreachable"]),
                      "new_repos": len(changes["new_repos"]), "new_skills": len(changes["new_skills"]),
                      "removed_skills": len(changes["removed_skills"]),
                      "changed_skills": len(changes["changed_skills"])}, indent=1))


if __name__ == "__main__":
    main()
