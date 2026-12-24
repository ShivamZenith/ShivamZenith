#!/usr/bin/env python3
"""
radar.py - draw a radar (spider) chart as a dark/light SVG pair.

Two sources:

  self-rated   values you make up, 0..100, from a json file
      python scripts/radar.py --data assets/skills.json -o assets/radar

  honest       real language bytes counted across your public repos
      python scripts/radar.py --github YOUR_USERNAME -o assets/radar-langs \
          --limit 7 --values --curve 0.4 \
          --exclude "shell,makefile,dockerfile,batchfile,procfile"

The language mode talks to the GitHub API.  A token in $GITHUB_TOKEN (or
$METRICS_TOKEN) raises the rate limit and lets private-repo bytes count; it
runs fine without one, just rate-limited.

Only dependency: the standard library.
"""
import argparse
import json
import math
import os
import sys
import urllib.request
import urllib.error

ACCENT = "#39d353"
RING_DARK = "#30363d"
RING_LIGHT = "#d0d7de"
LABEL_DARK = "#c9d1d9"
LABEL_LIGHT = "#1f2328"
MUTED_DARK = "#8b949e"
MUTED_LIGHT = "#656d76"

SIZE = 500
R = 150                     # radius of the outer ring
CX = CY = SIZE / 2


# --------------------------------------------------------------------------- #
# data sources
# --------------------------------------------------------------------------- #
def from_file(path):
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    title = data.get("title", "Skill Radar")
    axes = [(a["label"], float(a["value"])) for a in data["axes"]]
    return title, axes


def gh_get(url, token):
    req = urllib.request.Request(url, headers={
        "Accept": "application/vnd.github+json",
        "User-Agent": "radar.py",
        **({"Authorization": f"Bearer {token}"} if token else {}),
    })
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read().decode())


def from_github(user, token, exclude, limit, curve):
    """Sum language bytes across the user's public (and, with a token, private) repos."""
    totals = {}
    page = 1
    while True:
        repos = gh_get(
            f"https://api.github.com/users/{user}/repos"
            f"?per_page=100&page={page}&type=owner", token)
        if not repos:
            break
        for repo in repos:
            if repo.get("fork"):
                continue
            try:
                langs = gh_get(repo["languages_url"], token)
            except urllib.error.URLError:
                continue
            for lang, nbytes in langs.items():
                totals[lang] = totals.get(lang, 0) + nbytes
        if len(repos) < 100:
            break
        page += 1

    for ex in exclude:
        totals.pop(ex, None)
        for k in list(totals):
            if k.lower() == ex.lower():
                totals.pop(k, None)
    if not totals:
        sys.exit("radar: no language bytes found for " + user)

    ranked = sorted(totals.items(), key=lambda kv: kv[1], reverse=True)[:limit]
    biggest = ranked[0][1]
    # a log-ish scale so one dominant language is not a single spike
    axes = [(lang, 100.0 * (nbytes / biggest) ** curve) for lang, nbytes in ranked]
    return "Languages", axes


# --------------------------------------------------------------------------- #
# geometry
# --------------------------------------------------------------------------- #
def point(i, n, radius):
    ang = -math.pi / 2 + 2 * math.pi * i / n        # start at 12 o'clock
    return CX + radius * math.cos(ang), CY + radius * math.sin(ang)


def polygon(values):
    n = len(values)
    pts = [point(i, n, R * v / 100.0) for i, v in enumerate(values)]
    return " ".join(f"{x:.1f},{y:.1f}" for x, y in pts)


# --------------------------------------------------------------------------- #
# rendering
# --------------------------------------------------------------------------- #
def render(title, axes, theme, show_values):
    ring = RING_DARK if theme == "dark" else RING_LIGHT
    label = LABEL_DARK if theme == "dark" else LABEL_LIGHT
    muted = MUTED_DARK if theme == "dark" else MUTED_LIGHT
    n = len(axes)
    labels = [a[0] for a in axes]
    values = [max(0.0, min(100.0, a[1])) for a in axes]

    out = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {SIZE} {SIZE}" '
        f'width="{SIZE}" height="{SIZE}" font-family="JetBrains Mono, Consolas, monospace">'
    ]
    out.append(f'<text x="{CX}" y="26" text-anchor="middle" fill="{label}" '
               f'font-size="15" font-weight="600">{title}</text>')

    # concentric rings
    for frac in (0.25, 0.5, 0.75, 1.0):
        out.append(f'<circle cx="{CX}" cy="{CY}" r="{R*frac:.1f}" fill="none" '
                   f'stroke="{ring}" stroke-width="1"/>')
    # spokes
    for i in range(n):
        x, y = point(i, n, R)
        out.append(f'<line x1="{CX}" y1="{CY}" x2="{x:.1f}" y2="{y:.1f}" '
                   f'stroke="{ring}" stroke-width="1"/>')

    # the value polygon
    out.append(f'<polygon points="{polygon(values)}" fill="{ACCENT}" '
               f'fill-opacity="0.22" stroke="{ACCENT}" stroke-width="2" '
               f'stroke-linejoin="round"/>')
    for i, v in enumerate(values):
        x, y = point(i, n, R * v / 100.0)
        out.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="3" fill="{ACCENT}"/>')

    # axis labels (and optional numbers)
    for i, name in enumerate(labels):
        lx, ly = point(i, n, R + 22)
        anchor = "middle"
        if lx < CX - 4:
            anchor = "end"
        elif lx > CX + 4:
            anchor = "start"
        txt = name
        out.append(f'<text x="{lx:.1f}" y="{ly:.1f}" text-anchor="{anchor}" '
                   f'fill="{label}" font-size="12" dominant-baseline="middle">{txt}</text>')
        if show_values:
            out.append(f'<text x="{lx:.1f}" y="{ly+13:.1f}" text-anchor="{anchor}" '
                       f'fill="{muted}" font-size="10" '
                       f'dominant-baseline="middle">{axes[i][1]:.0f}</text>')

    out.append("</svg>")
    return "".join(out)


def build(args):
    if args.github:
        token = os.environ.get("GITHUB_TOKEN") or os.environ.get("METRICS_TOKEN")
        exclude = [e.strip() for e in args.exclude.split(",") if e.strip()]
        title, axes = from_github(args.github, token, exclude, args.limit, args.curve)
    else:
        if not args.data:
            sys.exit("radar: pass --data FILE or --github USER")
        title, axes = from_file(args.data)
        axes = axes[: args.limit] if args.limit else axes

    if args.title:
        title = args.title

    written = []
    for theme in ("dark", "light"):
        svg = render(title, axes, theme, args.values)
        path = f"{args.output}-{theme}.svg"
        with open(path, "w", encoding="utf-8") as f:
            f.write(svg)
        written.append(path)
    return written


def parse_args(argv=None):
    p = argparse.ArgumentParser(description="Draw a radar chart as a dark/light SVG pair.")
    p.add_argument("--data", help="skills json: {title, axes:[{label,value}]}")
    p.add_argument("--github", help="username - count real language bytes instead")
    p.add_argument("-o", "--output", default="assets/radar", help="output path prefix")
    p.add_argument("--limit", type=int, default=7, help="max axes (5-8 reads best)")
    p.add_argument("--values", action="store_true", help="print the number by each axis")
    p.add_argument("--curve", type=float, default=0.4,
                   help="value scaling: 1.0 linear, 0.5 sqrt, 0.4 flatter (log-ish)")
    p.add_argument("--exclude", default="",
                   help="comma list of languages to drop (--github mode)")
    p.add_argument("--title", help="override the chart title")
    return p.parse_args(argv)


if __name__ == "__main__":
    files = build(parse_args())
    for f in files:
        print("wrote", f)
