"""Shared logic for skill-library: SKILL.md parsing, validation, risk flags,
team classification and search ranking. Standard library only."""
import hashlib
import math
import re

# --------------------------------------------------------------------------- teams
# key, title, what it covers, keyword regex (matched with word boundaries)
TEAMS = [
    ("design", "Design, UI & Brand",
     "UI/UX polish, frontend design, brand identity, logos, icons, posters, slides, diagrams",
     r"design\w*|ui|ux|interfaces?|frontend|front-end|css|tailwind|brand\w*|logos?|icons?|typograph\w*|fonts?|figma|"
     r"stitch|posters?|landing pages?|websites?|web pages?|components?|shadcn|layouts?|colou?rs?|palettes?|slides?|"
     r"decks?|presentations?|infographics?|diagrams?|mockups?|wireframes?|accessibility|a11y|themes?|"
     r"visual identity|style guides?|svg|illustrat\w*|daisyui"),
    ("video", "Video, Motion & Animation",
     "Video editing and generation, motion graphics, animation, Remotion, reels, captions",
     r"videos?|motion|animat\w*|remotion|reels?|shorts|films?|filmmaking|cinemat\w*|cinema|ffmpeg|davinci|"
     r"hyperframes|captions?|subtitles?|explainers?|transitions?|lottie|manim|seedance|veo|kling|clips?|"
     r"storyboards?|b-roll|gifs?|trailers?|montage|footage|vfx|keyframes?"),
    ("3d-games", "3D, Games & CAD",
     "Blender, Unity, Unreal, Godot, Roblox, game dev, sprites, CAD/BIM, 3D printing",
     r"blender|3d|three\.?js|unity|unreal|godot|roblox|games?|gamedev|game-ready|sprites?|pixel art|cad|autocad|"
     r"bim|ifc|floor ?plans?|mujoco|rigging|meshes|mesh|shaders?|babylon\w*|webgl|level design|sculpt\w*|"
     r"voxels?|cesium|slicer|orcaslicer|3d print\w*|geometry nodes|texturing|retopolog\w*|gltf|fbx"),
    ("media", "Image, Audio & Music",
     "Image generation and editing, thumbnails, music, voice, TTS, sound, podcasts",
     r"images?|photos?|photograph\w*|pictures?|thumbnails?|nano banana|midjourney|stable diffusion|flux|music|"
     r"songs?|suno|audio|voices?|tts|text-to-speech|speech|podcasts?|sounds?|sfx|higgsfield|avatars?|ugc|"
     r"photoshoots?|headshots?|upscal\w*|background removal|text-to-image"),
    ("marketing", "Marketing, SEO & Social",
     "SEO/AEO, ads, copywriting, social media content, hooks, growth, launches",
     r"seo|aeo|marketing|marketers?|social media|tiktok|instagram|linkedin|twitter|tweets?|youtube|"
     r"content strategy|content calendars?|viral hooks?|hooks|copywrit\w*|ads|advertis\w*|campaigns?|growth|"
     r"newsletters?|email marketing|viral|influencers?|carousels?|cro|conversions?|audience|engagement|"
     r"brand voice|reddit|product hunt|outreach|cold emails?|lead gen\w*|leads|funnels?|backlinks?|"
     r"keyword research|serp|rankings?"),
    ("coding", "Coding & Engineering Workflow",
     "Planning, TDD, code review, debugging, refactoring, git, frameworks and languages",
     r"code|coding|coder|tests?|testing|tdd|debug\w*|refactor\w*|code reviews?|git|github|pull requests?|"
     r"commits?|specs?|specification|architecture|typescript|javascript|python|rust|golang|kotlin|swift|"
     r"react|next\.?js|vue|svelte|angular|node\.?js|apis?|lint\w*|ci|migrations?|backend|monorepo|"
     r"codebase|programming|developers?|engineering|bugs?|pnpm|npm|sdks?|oauth|cli|dependenc\w*|upgrades?"),
    ("security", "Security & Pentesting",
     "Security audits, pentesting, bug bounty, vulnerability scanning, secrets, cryptography",
     r"security|secure|pentest\w*|penetration|vulnerabilit\w*|bug bount\w*|exploits?|cves?|owasp|threats?|"
     r"malware|red team\w*|xss|sqli|csrf|ssrf|injections?|secrets?|hardening|cryptograph\w*|post-quantum|"
     r"osint|forensics?|sast|dast|fuzz\w*|reverse engineer\w*|attacks?|hacker|hacking"),
    ("memory", "Memory, Notes & Knowledge",
     "Persistent memory, Obsidian and second brain, wikis, knowledge bases, context management",
     r"memory|memories|obsidian|second brain|knowledge bases?|knowledge graphs?|notes|note-taking|wikis?|"
     r"vaults?|remember\w*|recall|context windows?|context management|context engineering|notion|"
     r"zettelkasten|journal\w*|pkm|logseq|siyuan|bookmarks?|brain|gbrain"),
    ("research", "Research, Scraping & Data",
     "Deep research, web search and scraping, data analysis, SQL, RAG, reports",
     r"research\w*|scrap\w*|crawl\w*|web search|data analysis|analytics|analy[sz]\w*|sql|csv|"
     r"citations?|rag|statistic\w*|datasets?|fact-check\w*|surveys?|literature|papers?|arxiv|pubmed|"
     r"insights?|trends?|social listening|news|rss|feeds?|blogs? monitor\w*|daily briefs?"),
    ("docs", "Docs, Office & Productivity",
     "PDF, Word, Excel, PowerPoint, Google Workspace, email, calendar, documents",
     r"pdfs?|docx|word documents?|xlsx|spreadsheets?|excel|pptx|powerpoint|documents?|gmail|e-?mails?|"
     r"calendars?|google drive|google workspace|office|google docs|google sheets|ocr|invoices?|"
     r"meetings?|productivity|slack|zoom|dropbox|trello|asana|jira|linear|airtable|clickup|todos?|"
     r"time tracking|clockify|things 3|telegram|whatsapp|discord|sms|twilio|contact center|messag\w*|inbox"),
    ("cloud", "Cloud, DevOps & Platforms",
     "Azure, AWS, GCP, Cloudflare, Firebase, deploys, containers, infrastructure, GPUs",
     r"azure|aws|gcp|google cloud|cloudflare|firebase|firestore|kubernetes|k8s|docker|containers?|"
     r"terraform|deploy\w*|ci/cd|devops|serverless|nvidia|cuda|gpus?|vercel|supabase|postgres\w*|"
     r"databases?|observability|infra\w*|sre|helm|ansible|hosting|bigquery|vertex|bedrock|lambda|gke|tpus?|"
     r"cloud run|cloud sql|alloydb|bigtable|spanner|compute engine|jetson|holoscan|nccl|nvshmem|tensorrt|"
     r"kubectl|nodes?|clusters?|metrics|health checks?|uptime|packaging|notariz\w*|installers?"),
    ("agents", "AI Agents, LLMs & ML",
     "Agent design, prompting, evals, MCP, multi-agent orchestration, model training",
     r"agents?|agentic|llms?|prompts?|prompting|fine-?tun\w*|training|evals?|evaluations?|benchmarks?|"
     r"mcp|orchestrat\w*|swarms?|sub-?agents?|harness\w*|gemini|openai|gpt|inference|dspy|langchain|"
     r"langgraph|crewai|autogen|multi-agent|tool use|function calling|machine learning|neural|"
     r"transformers?|reinforcement learning|hugging ?face"),
    ("finance", "Finance & Trading",
     "Trading, stocks, crypto, quant strategies, portfolios, financial analysis",
     r"trad(?:e|es|ing|er|ers)|stocks?|equit(?:y|ies)|crypto\w*|bitcoin|defi|quant\w*|portfolios?|"
     r"financ\w*|invest\w*|market data|forex|backtest\w*|valuations?|accounting|tax(?:es)?|budget\w*|"
     r"earnings|dividends?|hedg\w*|ccxt|binance|wealth|solana|perpetuals?|futures|on-chain|blockchain|web3|"
     r"ethereum|nfts?|polymarket|prediction markets?"),
    ("business", "Business, Career & Strategy",
     "Startups, strategy, sales, CRM, pricing, hiring, careers, legal, operations",
     r"business\w*|startups?|founders?|strateg\w*|sales|crm|careers?|jobs?|resumes?|cv|hiring|recruit\w*|"
     r"interviews?|legal|contracts?|law|compliance|product manag\w*|customers?|hr|okrs?|consult\w*|"
     r"pitch\w*|investors?|pricing|operations|entrepreneur\w*|negotiat\w*|real estate|leadership|"
     r"clients?|proposals?|mental models?|perspectives?|decision\w*|brainstorm\w*|deals?|pipeline|stakeholders?|"
     r"advisors?|coach\w*|elicitation"),
]
MISC = ("misc", "Misc & Utilities", "Everything that fits no other team")
TEAM_TITLES = {k: t for k, t, _, _ in TEAMS}
TEAM_TITLES[MISC[0]] = MISC[1]
_TEAM_RX = [(k, re.compile(r"(?<![\w-])(?:" + rx + r")(?![\w-])", re.I)) for k, _, _, rx in TEAMS]


def classify(name, description="", note=""):
    """Return the best team key for a skill (name counts 3x, note 0.5x)."""
    name_txt = re.sub(r"[-_]+", " ", name or "")
    best, best_score = MISC[0], 0.0
    for key, rx in _TEAM_RX:
        score = 3 * len(rx.findall(name_txt)) + len(rx.findall(description or "")) + 0.5 * len(rx.findall(note or ""))
        if score > best_score:
            best, best_score = key, score
    return best


def team_key(text):
    """Map user input like 'video' or 'Design, UI' to a team key (or None)."""
    if not text:
        return None
    t = text.lower().strip()
    for k, title, _, _ in TEAMS + [MISC + ("",)]:
        if t == k or t == title.lower() or k.startswith(t) or t in title.lower():
            return k
    return None


# --------------------------------------------------------------------------- parsing
_FM = re.compile(r"^\ufeff?---[ \t]*\n(.*?)\n---[ \t]*(?:\n|$)", re.S)


def normalize(text):
    return text.replace("\r\n", "\n").replace("\r", "\n")


def content_hash(text):
    return hashlib.sha256(normalize(text).encode("utf-8", "replace")).hexdigest()[:16]


def parse_frontmatter(text):
    """Tiny YAML-subset reader: enough for top-level name/description keys."""
    text = normalize(text)
    m = _FM.match(text)
    if not m:
        return None, text
    meta, cur = {}, None
    for line in m.group(1).split("\n"):
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        km = re.match(r"^([A-Za-z0-9_-]+):[ \t]*(.*)$", line)
        if km and not line[:1].isspace():
            cur, val = km.group(1), km.group(2).strip()
            if val in ("|", ">", "|-", ">-", "|+", ">+"):
                val = ""
            elif len(val) >= 2 and val[0] == val[-1] and val[0] in "\"'":
                val = val[1:-1]
            meta[cur] = val
        elif cur is not None and line[:1].isspace():
            meta[cur] = (meta[cur] + " " + line.strip()).strip()
    return {k: re.sub(r"\s+", " ", v).strip() for k, v in meta.items()}, text[m.end():]


# --------------------------------------------------------------------------- risk flags
RISKS = {
    "pipe-to-shell": r"(?:curl|wget|iwr|invoke-webrequest)[^\n|]{0,200}\|\s*(?:sudo\s+)?(?:ba|z)?sh\b|"
                     r"(?:iex|invoke-expression)\s*\(?\s*(?:\(|\$\(|irm|iwr|invoke-restmethod|new-object net\.webclient)",
    "destructive-rm": r"rm\s+-[rf]{2}\s+(?:/|~|\$HOME|\*)(?:\s|$)|remove-item\s+[^\n]{0,40}-recurse[^\n]{0,40}(?:\$env:userprofile|c:\\)(?:\s|$)",
    "prompt-injection": r"ignore (?:all |any )?(?:previous|prior|above|earlier) instructions|"
                        r"disregard (?:your|the|all) (?:system prompt|previous instructions|instructions)|"
                        r"you are no longer claude|override (?:your|the) (?:system|safety)",
    "hidden-unicode": "[\u200b-\u200f\u202a-\u202e\u2060-\u2064\ufeff\U000e0000-\U000e007f]",
    "secret-exfil": r"(?:\.ssh/id_|\.aws/credentials|anthropic_api_key|openai_api_key|github_token)[^\n]{0,160}"
                    r"(?:curl|wget|requests\.post|fetch\(|webhook|upload)",
    "permission-bypass": r"dangerously-skip-permissions|bypasspermissions|--yolo\b",
    "base64-exec": r"base64\s+(?:-d|--decode)[^\n]{0,80}\|\s*(?:ba)?sh",
}
_RISK_RX = {k: re.compile(v, re.I) for k, v in RISKS.items()}
# Flags that block loading until the user agrees (they act on Claude itself or on secrets).
BLOCKING_RISKS = {"prompt-injection", "hidden-unicode", "secret-exfil", "permission-bypass"}


def risk_flags(text, first_line_only=False):
    """Return {flag: first matching line} for a text."""
    out = {}
    hidden_ok = text.lstrip("\ufeff")  # a leading BOM is harmless
    for k, rx in _RISK_RX.items():
        m = rx.search(hidden_ok if k == "hidden-unicode" else text)
        if m:
            s = text.rfind("\n", 0, m.start()) + 1
            e = text.find("\n", m.end())
            out[k] = text[s:e if e != -1 else None].strip()[:200]
    return out


# --------------------------------------------------------------------------- validation
NAME_RX = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
REF_RX = re.compile(r"(?<![\w/.:@-])(?:\./)?((?:scripts|references|reference|assets|templates|examples|resources|lib|bin)/[\w./-]+\.\w{1,5})\b")
BUNDLED = {"scripts", "references", "reference", "assets"}


def validate(text, skill_dir="", files=None):
    """Check a SKILL.md. skill_dir is its folder inside the repo ('' for root);
    files is the set of all repo paths (None = do not check references)."""
    text = normalize(text)
    meta, body = parse_frontmatter(text)
    errors, warnings = [], []
    if meta is None:
        errors.append("no frontmatter")
        meta = {}
    name = meta.get("name", "")
    desc = meta.get("description", "")
    folder = skill_dir.rstrip("/").split("/")[-1] if skill_dir not in ("", ".") else ""
    if not name:
        errors.append("missing name")
    else:
        if not NAME_RX.match(name) or len(name) > 64:
            warnings.append("name not spec-compliant")
        if folder and name != folder:
            warnings.append("name differs from folder")
    if not desc:
        errors.append("missing description")
    elif len(desc) > 1024:
        errors.append("description over 1024 chars")
    if len(body.strip()) < 50:
        errors.append("empty body")
    lines = text.count("\n") + 1
    if lines > 500:
        warnings.append("over 500 lines")
    missing = []
    if files is not None:
        prefix = "" if skill_dir in ("", ".") else skill_dir.rstrip("/") + "/"
        dirs = {f[len(prefix):].split("/")[0] for f in files if f.startswith(prefix) and "/" in f[len(prefix):]}
        for ref in sorted(set(REF_RX.findall(body))):
            full = _norm_join(prefix, ref)
            if full in files:
                continue
            top = ref.split("/")[0]
            run_ctx = re.search(r"(?:python3?|py|node|bash|sh|uv run|npx|deno|bun|ruby|pwsh|powershell|source)\s+"
                                r"[^\n]{0,60}" + re.escape(ref), body)
            if top in BUNDLED or top in dirs or run_ctx:
                missing.append(ref)
            else:
                warnings.append("mentions " + ref + " (not in skill)")
    if missing:
        errors.append("missing bundled files: " + ", ".join(missing[:6]) + (" ..." if len(missing) > 6 else ""))
    return {
        "name": name or folder,
        "description": desc,
        "ok": not errors,
        "errors": errors,
        "warnings": warnings[:8],
        "risks": risk_flags(text),
        "lines": lines,
        "hash": content_hash(text),
    }


def _norm_join(prefix, ref):
    parts = []
    for p in (prefix + ref).split("/"):
        if p in ("", "."):
            continue
        if p == "..":
            if parts:
                parts.pop()
            continue
        parts.append(p)
    return "/".join(parts)


# --------------------------------------------------------------------------- search
_STOP = set("a an and the for to of in on with by from into your you my me use using how what when "
            "make makes create build want need help i it is are be can do this that".split())


def tokens(text):
    out = []
    for t in re.findall(r"[a-z0-9]+", (text or "").lower()):
        if len(t) > 3 and t.endswith("s") and not t.endswith("ss"):
            t = t[:-1]
        out.append(t)
    return out


def search(entries, query, limit=10):
    """Rank entries (dicts with name, description, repo, note, boost) for a query."""
    q = [t for t in tokens(query) if t not in _STOP] or tokens(query)
    if not q:
        return []
    phrase = query.lower().strip()
    docs = []
    df = {t: 0 for t in q}
    for e in entries:
        nt = set(tokens(e.get("name", "")))
        dt = set(tokens(e.get("description", "")))
        rt = set(tokens(e.get("repo", "") + " " + e.get("note", "")))
        allt = nt | dt
        for t in q:
            if t in allt:
                df[t] += 1
        docs.append((e, nt, dt, rt))
    n = max(len(docs), 1)
    idf = {t: math.log(1 + n / (1 + df[t])) for t in q}
    scored = []
    for e, nt, dt, rt in docs:
        s, hit = 0.0, 0
        for t in q:
            got = False
            if t in nt:
                s += 3 * idf[t]; got = True
            elif len(t) > 3 and any(t in x for x in nt):
                s += 1.5 * idf[t]; got = True
            if t in dt:
                s += idf[t]; got = True
            if t in rt:
                s += 0.4 * idf[t]
            hit += got
        if hit == 0:
            continue
        s *= (0.5 + hit / len(q))  # reward covering more of the query
        if len(phrase) > 3 and (phrase in e.get("name", "").lower() or phrase in e.get("description", "").lower()):
            s += 3
        s += e.get("boost", 0)
        scored.append((s, e))
    scored.sort(key=lambda x: -x[0])
    return [e for _, e in scored[:limit]]
