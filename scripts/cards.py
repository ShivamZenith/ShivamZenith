#!/usr/bin/env python3
"""
cards.py - draw a stat card and a set of project cards as self-hosted SVGs.

Everything is pulled live from the GitHub API *when this runs* and written to
static files in your repo, so the numbers track reality without pointing your
README at someone else's server that can 503 on you.

    python scripts/cards.py --user YOUR_USERNAME --out assets

Which repos get a project card, and their one-line pitch, is read from
assets/projects.json:

    { "projects": [
        { "repo": "twiggy-genie", "description": "Food ordering over MCP ..." },
        ...
    ] }

A token in $GITHUB_TOKEN / $METRICS_TOKEN raises the rate limit (and lets the
cards workflow fall back to the built-in token gracefully). Standard library only.
"""
import argparse
import json
import os
import sys
import urllib.request
import urllib.error
import xml.sax.saxutils as sx

ACCENT = "#39d353"
THEMES = {
    "dark":  dict(bg="#0d1117", card="#161b22", border="#30363d",
                  title="#e6edf3", text="#c9d1d9", muted="#8b949e"),
    "light": dict(bg="#ffffff", card="#f6f8fa", border="#d0d7de",
                  title="#1f2328", text="#1f2328", muted="#656d76"),
}
# a few common language colours (GitHub's linguist palette)
LANG_COLOR = {
    "JavaScript": "#f1e05a", "TypeScript": "#3178c6", "Python": "#3572A5",
    "HTML": "#e34c26", "CSS": "#563d7c", "Java": "#b07219", "C++": "#f34b7d",
    "C": "#555555", "Go": "#00ADD8", "Rust": "#dea584", "Shell": "#89e051",
    "Dart": "#00B4AB", "PHP": "#4F5D95", "Ruby": "#701516", "Vue": "#41b883",
    "Jupyter Notebook": "#DA5B0B", "Kotlin": "#A97BFF", "Swift": "#F05138",
}


def gh_get(url, token):
    req = urllib.request.Request(url, headers={
        "Accept": "application/vnd.github+json",
        "User-Agent": "cards.py",
        **({"Authorization": f"Bearer {token}"} if token else {}),
    })
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read().decode())


def esc(s):
    return sx.escape(str(s))


# --------------------------------------------------------------------------- #
# data
# --------------------------------------------------------------------------- #
def fetch_user_and_repos(user, token):
    profile = gh_get(f"https://api.github.com/users/{user}", token)
    repos, page = [], 1
    while True:
        batch = gh_get(f"https://api.github.com/users/{user}/repos"
                       f"?per_page=100&page={page}&type=owner", token)
        if not batch:
            break
        repos += batch
        if len(batch) < 100:
            break
        page += 1
    return profile, repos


# --------------------------------------------------------------------------- #
# svg building blocks
# --------------------------------------------------------------------------- #
def card_open(w, h, t):
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" '
            f'width="{w}" height="{h}" '
            f'font-family="JetBrains Mono, Consolas, monospace">'
            f'<rect x="1" y="1" width="{w-2}" height="{h-2}" rx="10" '
            f'fill="{t["card"]}" stroke="{ACCENT}" stroke-opacity="0.5" stroke-width="1.5"/>')


def stat_card(profile, repos, theme):
    t = THEMES[theme]
    stars = sum(r.get("stargazers_count", 0) for r in repos if not r.get("fork"))
    forks = sum(r.get("forks_count", 0) for r in repos if not r.get("fork"))
    public = profile.get("public_repos", len([r for r in repos if not r.get("fork")]))
    followers = profile.get("followers", 0)
    name = profile.get("name") or profile.get("login")

    w, h = 460, 200
    out = [card_open(w, h, t)]
    out.append(f'<text x="24" y="40" fill="{t["title"]}" font-size="17" '
               f'font-weight="600">{esc(name)} · stats</text>')
    out.append(f'<line x1="24" y1="56" x2="{w-24}" y2="56" stroke="{t["border"]}"/>')
    stats = [("Stars earned", stars), ("Repositories", public),
             ("Followers", followers), ("Total forks", forks)]
    for i, (lbl, val) in enumerate(stats):
        col = 24 + (i % 2) * 220
        row = 96 + (i // 2) * 60
        out.append(f'<text x="{col}" y="{row}" fill="{ACCENT}" font-size="26" '
                   f'font-weight="700">{val:,}</text>')
        out.append(f'<text x="{col}" y="{row+20}" fill="{t["muted"]}" '
                   f'font-size="12">{esc(lbl)}</text>')
    out.append("</svg>")
    return "".join(out)


def project_card(repo, description, theme):
    t = THEMES[theme]
    name = repo["name"]
    lang = repo.get("language") or ""
    lang_c = LANG_COLOR.get(lang, "#8b949e")
    stars = repo.get("stargazers_count", 0)
    forks = repo.get("forks_count", 0)
    desc = description or repo.get("description") or "No description yet."
    # wrap description to two lines (~42 chars each)
    words, lines, cur = desc.split(), [], ""
    for wd in words:
        if len(cur) + len(wd) + 1 > 42:
            lines.append(cur)
            cur = wd
        else:
            cur = (cur + " " + wd).strip()
        if len(lines) == 2:
            break
    if cur and len(lines) < 2:
        lines.append(cur)
    if len(" ".join(words)) > len(" ".join(lines)):
        lines[-1] = lines[-1].rstrip(".") + " …"

    w, h = 460, 150
    out = [card_open(w, h, t)]
    out.append(f'<text x="22" y="38" fill="{ACCENT}" font-size="16" '
               f'font-weight="700">{esc(name)}</text>')
    for i, ln in enumerate(lines):
        out.append(f'<text x="22" y="{66 + i*20}" fill="{t["text"]}" '
                   f'font-size="12.5">{esc(ln)}</text>')
    # footer: language dot + stars + forks
    fy = h - 24
    if lang:
        out.append(f'<circle cx="28" cy="{fy-4}" r="6" fill="{lang_c}"/>')
        out.append(f'<text x="42" y="{fy}" fill="{t["muted"]}" '
                   f'font-size="12.5">{esc(lang)}</text>')
    # star
    sx0 = w - 150
    out.append(f'<path transform="translate({sx0},{fy-13}) scale(0.62)" fill="{t["muted"]}" '
               f'd="M8 .25l2.4 4.9 5.4.8-3.9 3.8.92 5.37L8 12.6 3.18 15.1l.92-5.37L.2 5.95l5.4-.8z"/>')
    out.append(f'<text x="{sx0+16}" y="{fy}" fill="{t["muted"]}" font-size="12.5">{stars}</text>')
    # fork
    fx0 = w - 80
    out.append(f'<g transform="translate({fx0},{fy-13})" stroke="{t["muted"]}" '
               f'stroke-width="1.6" fill="none">'
               f'<circle cx="2.5" cy="2.5" r="2.2"/><circle cx="11.5" cy="2.5" r="2.2"/>'
               f'<circle cx="7" cy="13" r="2.2"/>'
               f'<path d="M2.5 4.7V6c0 1.4 1 2 2 2h5c1 0 2-.6 2-2V4.7M7 8v2.8"/></g>')
    out.append(f'<text x="{fx0+18}" y="{fy}" fill="{t["muted"]}" font-size="12.5">{forks}</text>')
    out.append("</svg>")
    return "".join(out)


# --------------------------------------------------------------------------- #
# main
# --------------------------------------------------------------------------- #
def build(args):
    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("METRICS_TOKEN")
    profile, repos = fetch_user_and_repos(args.user, token)
    by_name = {r["name"].lower(): r for r in repos}

    written = []
    for theme in ("dark", "light"):
        path = os.path.join(args.out, f"card-stats-{theme}.svg")
        with open(path, "w", encoding="utf-8") as f:
            f.write(stat_card(profile, repos, theme))
        written.append(path)

    pj_path = os.path.join(args.out, "projects.json")
    projects = []
    if os.path.exists(pj_path):
        with open(pj_path, encoding="utf-8") as f:
            projects = json.load(f).get("projects", [])

    for p in projects:
        slug = p["repo"].lower()
        repo = by_name.get(slug)
        if repo is None:
            # the repo is named in projects.json but not found on the account
            repo = {"name": p["repo"], "language": None,
                    "stargazers_count": 0, "forks_count": 0, "description": None}
            print(f"warning: repo '{p['repo']}' not found on {args.user}", file=sys.stderr)
        for theme in ("dark", "light"):
            path = os.path.join(args.out, f"card-{p['repo']}-{theme}.svg")
            with open(path, "w", encoding="utf-8") as f:
                f.write(project_card(repo, p.get("description"), theme))
            written.append(path)
    return written


def parse_args(argv=None):
    p = argparse.ArgumentParser(description="Draw stat + project cards as self-hosted SVGs.")
    p.add_argument("--user", required=True, help="GitHub username")
    p.add_argument("--out", default="assets", help="output directory (default: assets)")
    return p.parse_args(argv)


if __name__ == "__main__":
    files = build(parse_args())
    for f in files:
        print("wrote", f)
