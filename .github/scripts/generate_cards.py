#!/usr/bin/env python3
"""Generate clean, self-hosted Light & Dark GitHub stats and top-language SVGs."""
import json
import os
import sys
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

GRAPHQL_SUMMARY = """
query($login: String!) {
  user(login: $login) {
    name
    login
    repositories(ownerAffiliations: OWNER, isFork: false, privacy: PUBLIC) {
      totalCount
    }
    pullRequests(states: MERGED) {
      totalCount
    }
    contributionsCollection {
      contributionCalendar {
        totalContributions
        weeks {
          contributionDays {
            contributionCount
          }
        }
      }
    }
  }
}
"""

GRAPHQL_REPOS_PAGE = """
query($login: String!, $cursor: String) {
  user(login: $login) {
    repositories(first: 100, after: $cursor, ownerAffiliations: OWNER, isFork: false, privacy: PUBLIC) {
      pageInfo {
        hasNextPage
        endCursor
      }
      nodes {
        stargazerCount
        languages(first: 6, orderBy: {field: SIZE, direction: DESC}) {
          edges {
            size
            node {
              name
              color
            }
          }
        }
      }
    }
  }
}
"""

EXCLUDE_LANGS = {"HTML", "CSS", "SCSS", "Makefile", "Dockerfile", "Shell", "Jupyter Notebook", "MDX", "TeX"}

THEMES = {
    "light": {
        "bg": "#ffffff",
        "border": "#d8dee4",
        "title": "#1f2328",
        "muted": "#656d76",
        "accent": "#0d9488",
        "accent_fill_top": "0.22",
        "accent_fill_bot": "0.02",
        "pill_bg": "#f6f8fa",
        "pill_border": "#e5e9ef",
        "track": "#eaeef2",
        "grid": "#eef1f4",
    },
    "dark": {
        "bg": "#0d1117",
        "border": "#30363d",
        "title": "#e6edf3",
        "muted": "#8b949e",
        "accent": "#34d4bc",
        "accent_fill_top": "0.28",
        "accent_fill_bot": "0.02",
        "pill_bg": "#161b22",
        "pill_border": "#262c36",
        "track": "#21262d",
        "grid": "#21262d",
    },
}


def gql_post(query: str, variables: dict, token: str) -> dict:
    payload = json.dumps({"query": query, "variables": variables}).encode("utf-8")
    req = urllib.request.Request(
        "https://api.github.com/graphql",
        data=payload,
        headers={
            "Authorization": f"bearer {token}",
            "Content-Type": "application/json",
            "User-Agent": "chicogong-profile-card-generator",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=20) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    if "errors" in data:
        raise RuntimeError(f"GraphQL errors: {data['errors']}")
    return data["data"]


def fetch_github_data(username: str, token: str) -> dict:
    user = gql_post(GRAPHQL_SUMMARY, {"login": username}, token)["user"]
    total_repos = user["repositories"]["totalCount"]
    merged_prs = user["pullRequests"]["totalCount"]

    total_stars = 0
    lang_bytes: dict[str, int] = {}
    lang_colors: dict[str, str] = {}
    cursor = None
    for _ in range(10):
        page = gql_post(GRAPHQL_REPOS_PAGE, {"login": username, "cursor": cursor}, token)["user"]["repositories"]
        for repo in page["nodes"]:
            total_stars += repo["stargazerCount"]
            for edge in repo["languages"]["edges"]:
                name = edge["node"]["name"]
                if name in EXCLUDE_LANGS:
                    continue
                lang_bytes[name] = lang_bytes.get(name, 0) + edge["size"]
                lang_colors[name] = edge["node"]["color"] or "#0d9488"
        if not page["pageInfo"]["hasNextPage"]:
            break
        cursor = page["pageInfo"]["endCursor"]

    sorted_langs = sorted(lang_bytes.items(), key=lambda x: x[1], reverse=True)[:6]
    total_lang_bytes = sum(v for _, v in sorted_langs) or 1
    languages = [
        {"name": name, "pct": round(size * 100.0 / total_lang_bytes, 1), "color": lang_colors.get(name, "#0d9488")}
        for name, size in sorted_langs
    ]

    cal = user["contributionsCollection"]["contributionCalendar"]
    total_contribs = cal["totalContributions"]
    week_sums = [sum(d["contributionCount"] for d in w["contributionDays"]) for w in cal["weeks"]]
    if len(week_sums) >= 12:
        step = len(week_sums) / 12.0
        buckets = [sum(week_sums[int(round(i * step)):max(int(round((i + 1) * step)), int(round(i * step)) + 1)]) for i in range(12)]
    else:
        buckets = week_sums or [0] * 12

    return {
        "name": "Chico Gong",
        "login": user["login"],
        "total_contributions": total_contribs,
        "total_repos": total_repos,
        "total_stars": total_stars,
        "merged_prs": merged_prs,
        "monthly_contribs": buckets,
        "languages": languages,
    }


def fmt_num(n: int) -> str:
    if n >= 10000:
        return f"{n / 1000:.1f}k"
    if n >= 1000:
        return f"{n:,}"
    return str(n)


def esc(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def build_smooth_path(points: list[tuple[float, float]]) -> str:
    if len(points) < 2:
        return ""
    d = [f"M {points[0][0]:.1f},{points[0][1]:.1f}"]
    for i in range(len(points) - 1):
        x0, y0 = points[i]
        x1, y1 = points[i + 1]
        cx = (x0 + x1) / 2.0
        d.append(f"C {cx:.1f},{y0:.1f} {cx:.1f},{y1:.1f} {x1:.1f},{y1:.1f}")
    return " ".join(d)


def render_stats_svg(stats: dict, theme_name: str) -> str:
    t = THEMES[theme_name]
    w, h = 495, 178
    buckets = stats["monthly_contribs"]
    max_v = max(buckets) if any(buckets) else 1

    sx, sy, sw, sh = 248, 52, 223, 74
    pts = [(sx + (sw * i / max(len(buckets) - 1, 1)), sy + sh - (sh * (val / max_v) * 0.90) - 4) for i, val in enumerate(buckets)]
    line_d = build_smooth_path(pts)
    area_d = f"{line_d} L {pts[-1][0]:.1f},{sy + sh:.1f} L {pts[0][0]:.1f},{sy + sh:.1f} Z"
    last_x, last_y = pts[-1]

    metrics = [
        ("1Y Contributions", fmt_num(stats["total_contributions"])),
        ("Public Repos", fmt_num(stats["total_repos"])),
        ("Total Stars", fmt_num(stats["total_stars"])),
        ("Merged PRs", fmt_num(stats["merged_prs"])),
    ]
    pills_svg = []
    for idx, (label, val) in enumerate(metrics):
        px = 20 + (idx % 2) * 108
        py = 52 + (idx // 2) * 54
        pills_svg.append(
            f'<rect x="{px}" y="{py}" width="100" height="46" rx="8" fill="{t["pill_bg"]}" stroke="{t["pill_border"]}" stroke-width="1"/>'
            f'<text x="{px + 10}" y="{py + 21}" fill="{t["title"]}" font-size="14" font-weight="700" font-family="-apple-system,BlinkMacSystemFont,Segoe UI,Helvetica,Arial,sans-serif">{esc(val)}</text>'
            f'<text x="{px + 10}" y="{py + 36}" fill="{t["muted"]}" font-size="9.5" font-weight="500" font-family="-apple-system,BlinkMacSystemFont,Segoe UI,Helvetica,Arial,sans-serif">{esc(label)}</text>'
        )

    return f'''<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}" role="img" aria-label="GitHub Activity for {esc(stats["login"])}">
  <defs>
    <linearGradient id="sparkFill-{theme_name}" x1="0" y1="0" x2="0" y2="1">
      <stop offset="0%" stop-color="{t["accent"]}" stop-opacity="{t["accent_fill_top"]}"/>
      <stop offset="100%" stop-color="{t["accent"]}" stop-opacity="{t["accent_fill_bot"]}"/>
    </linearGradient>
  </defs>
  <rect x="0.5" y="0.5" width="{w - 1}" height="{h - 1}" rx="12" fill="{t["bg"]}" stroke="{t["border"]}" stroke-width="1"/>
  <circle cx="24" cy="27" r="4" fill="{t["accent"]}"/>
  <text x="35" y="31" fill="{t["title"]}" font-size="13.5" font-weight="650" font-family="-apple-system,BlinkMacSystemFont,Segoe UI,Helvetica,Arial,sans-serif">{esc(stats["name"])} · GitHub Activity</text>
  <text x="{w - 20}" y="31" text-anchor="end" fill="{t["muted"]}" font-size="10.5" font-weight="500" font-family="-apple-system,BlinkMacSystemFont,Segoe UI,Helvetica,Arial,sans-serif">@{esc(stats["login"])}</text>
  {"".join(pills_svg)}
  <line x1="{sx}" y1="{sy + sh}" x2="{sx + sw}" y2="{sy + sh}" stroke="{t["grid"]}" stroke-width="1"/>
  <line x1="{sx}" y1="{sy + sh/2:.1f}" x2="{sx + sw}" y2="{sy + sh/2:.1f}" stroke="{t["grid"]}" stroke-width="1" stroke-dasharray="3 3"/>
  <path d="{area_d}" fill="url(#sparkFill-{theme_name})"/>
  <path d="{line_d}" fill="none" stroke="{t["accent"]}" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"/>
  <circle cx="{last_x:.1f}" cy="{last_y:.1f}" r="3.5" fill="{t["accent"]}"/>
  <text x="{sx}" y="144" fill="{t["muted"]}" font-size="9.5" font-family="-apple-system,BlinkMacSystemFont,Segoe UI,Helvetica,Arial,sans-serif">12 months ago</text>
  <text x="{sx + sw}" y="144" text-anchor="end" fill="{t["muted"]}" font-size="9.5" font-family="-apple-system,BlinkMacSystemFont,Segoe UI,Helvetica,Arial,sans-serif">Now</text>
  <text x="{sx + sw}" y="162" text-anchor="end" fill="{t["muted"]}" font-size="9" font-family="-apple-system,BlinkMacSystemFont,Segoe UI,Helvetica,Arial,sans-serif">Updated {datetime.now(timezone.utc).strftime("%Y-%m-%d")}</text>
</svg>
'''


def render_langs_svg(stats: dict, theme_name: str) -> str:
    t = THEMES[theme_name]
    w, h = 345, 178
    langs = stats["languages"]
    bx, by, bw, bh = 20, 52, 305, 10
    bar_parts = []
    cur_x = float(bx)
    for i, lang in enumerate(langs):
        seg_w = bw * (lang["pct"] / 100.0)
        if i == len(langs) - 1:
            seg_w = max(0.0, (bx + bw) - cur_x)
        bar_parts.append(f'<rect x="{cur_x:.1f}" y="{by}" width="{max(seg_w, 1.0):.1f}" height="{bh}" fill="{lang["color"]}"/>')
        cur_x += seg_w

    legend_parts = []
    for idx, lang in enumerate(langs):
        lx = 20 + (idx % 2) * 156
        ly = 86 + (idx // 2) * 28
        legend_parts.append(
            f'<circle cx="{lx + 5}" cy="{ly - 4}" r="4.5" fill="{lang["color"]}"/>'
            f'<text x="{lx + 16}" y="{ly}" fill="{t["title"]}" font-size="11.5" font-weight="600" font-family="-apple-system,BlinkMacSystemFont,Segoe UI,Helvetica,Arial,sans-serif">{esc(lang["name"])}</text>'
            f'<text x="{lx + 144}" y="{ly}" text-anchor="end" fill="{t["muted"]}" font-size="11" font-weight="500" font-family="-apple-system,BlinkMacSystemFont,Segoe UI,Helvetica,Arial,sans-serif">{lang["pct"]:.1f}%</text>'
        )

    return f'''<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}" role="img" aria-label="Top Languages for {esc(stats["login"])}">
  <defs>
    <clipPath id="barClip-{theme_name}">
      <rect x="{bx}" y="{by}" width="{bw}" height="{bh}" rx="5"/>
    </clipPath>
  </defs>
  <rect x="0.5" y="0.5" width="{w - 1}" height="{h - 1}" rx="12" fill="{t["bg"]}" stroke="{t["border"]}" stroke-width="1"/>
  <text x="20" y="31" fill="{t["title"]}" font-size="13.5" font-weight="650" font-family="-apple-system,BlinkMacSystemFont,Segoe UI,Helvetica,Arial,sans-serif">Top Languages</text>
  <text x="{w - 20}" y="31" text-anchor="end" fill="{t["muted"]}" font-size="10" font-family="-apple-system,BlinkMacSystemFont,Segoe UI,Helvetica,Arial,sans-serif">Owned Repos</text>
  <rect x="{bx}" y="{by}" width="{bw}" height="{bh}" rx="5" fill="{t["track"]}"/>
  <g clip-path="url(#barClip-{theme_name})">{"".join(bar_parts)}</g>
  {"".join(legend_parts)}
</svg>
'''


def main() -> None:
    out_dir = Path(sys.argv[1] if len(sys.argv) > 1 else "dist")
    out_dir.mkdir(parents=True, exist_ok=True)
    username = os.environ.get("GITHUB_USERNAME", "chicogong")
    token = os.environ.get("GITHUB_TOKEN", "")
    if "--demo" in sys.argv or not token:
        stats = {
            "name": "Chico Gong",
            "login": username,
            "total_contributions": 20480,
            "total_repos": 229,
            "total_stars": 350,
            "merged_prs": 186,
            "monthly_contribs": [720, 480, 1450, 3900, 6150, 3400, 820, 650, 1100, 580, 920, 2310],
            "languages": [
                {"name": "TypeScript", "pct": 38.4, "color": "#3178c6"},
                {"name": "Python", "pct": 28.6, "color": "#3572A5"},
                {"name": "Go", "pct": 18.2, "color": "#00ADD8"},
                {"name": "C++", "pct": 7.5, "color": "#f34b7d"},
                {"name": "JavaScript", "pct": 4.8, "color": "#f1e05a"},
                {"name": "Rust", "pct": 2.5, "color": "#dea584"},
            ],
        }
    else:
        stats = fetch_github_data(username, token)

    for theme in ("light", "dark"):
        (out_dir / f"stats-{theme}.svg").write_text(render_stats_svg(stats, theme), encoding="utf-8")
        (out_dir / f"langs-{theme}.svg").write_text(render_langs_svg(stats, theme), encoding="utf-8")
    print(f"Generated 4 static SVGs in {out_dir}")


if __name__ == "__main__":
    main()
