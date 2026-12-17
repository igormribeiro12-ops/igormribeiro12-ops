"""Gera os cartões SVG do README (estatísticas, linguagens e calendário).

Roda no GitHub Actions (.github/workflows/stats.yml). Usa só a biblioteca
padrão do Python e a API GraphQL do GitHub com o token em GH_TOKEN.
"""

import datetime as dt
import json
import os
import sys
import urllib.request
from collections import defaultdict
from xml.sax.saxutils import escape

LOGIN = os.environ.get("GH_USER", "igormribeiro12-ops")
OUT_DIR = os.environ.get("OUT_DIR", "img")
API = "https://api.github.com/graphql"

# Mesmo tema escuro do resto do README.
BG = "#242731"
BORDER = "#444c56"
TITLE = "#ffffff"
TEXT = "#e6edf3"
MUTED = "#8b949e"
ACCENT = "#f78166"
FONT = "'Segoe UI', Ubuntu, 'Helvetica Neue', Arial, sans-serif"
CAL_LEVELS = ["#2d333b", "#0e4429", "#006d32", "#26a641", "#39d353"]
MONTHS = ["jan", "fev", "mar", "abr", "mai", "jun",
          "jul", "ago", "set", "out", "nov", "dez"]


def gql(query, variables=None):
    token = os.environ.get("GH_TOKEN")
    if not token:
        sys.exit("GH_TOKEN não definido")
    body = json.dumps({"query": query, "variables": variables or {}}).encode()
    req = urllib.request.Request(API, data=body, headers={
        "Authorization": "bearer " + token,
        "Content-Type": "application/json",
        "User-Agent": "readme-stats-action",
    })
    with urllib.request.urlopen(req, timeout=60) as resp:
        data = json.load(resp)
    if data.get("errors"):
        sys.exit("Erro da API: " + json.dumps(data["errors"]))
    return data["data"]


def fetch():
    user = gql("""
    query($login: String!) {
      user(login: $login) {
        name login createdAt
        pullRequests { totalCount }
        repositories(ownerAffiliations: OWNER, isFork: false, first: 100) {
          totalCount
          nodes {
            stargazerCount
            languages(first: 20, orderBy: {field: SIZE, direction: DESC}) {
              edges { size node { name color } }
            }
          }
        }
      }
    }""", {"login": LOGIN})["user"]

    now = dt.datetime.now(dt.timezone.utc)
    created = dt.datetime.fromisoformat(user["createdAt"].replace("Z", "+00:00"))
    fields = []
    for year in range(created.year, now.year + 1):
        start = "%d-01-01T00:00:00Z" % year
        end = "%d-12-31T23:59:59Z" % year
        fields.append(
            'y%d: contributionsCollection(from: "%s", to: "%s") {'
            " totalCommitContributions restrictedContributionsCount"
            " contributionCalendar { weeks { contributionDays { date contributionCount } } } }"
            % (year, start, end))
    fields.append(
        "last: contributionsCollection {"
        " totalCommitContributions"
        " contributionCalendar { totalContributions"
        " weeks { contributionDays { date contributionCount weekday } } } }")
    years = gql("query($login: String!) { user(login: $login) { %s } }"
                % " ".join(fields), {"login": LOGIN})["user"]
    return user, years


def streaks(days, today):
    """days: dict data -> contagem. Retorna (sequência atual, maior sequência)."""
    longest = run = 0
    for date in sorted(days):
        if date > today:
            break
        run = run + 1 if days[date] > 0 else 0
        longest = max(longest, run)
    # A sequência atual não quebra só porque hoje ainda não teve contribuição.
    current = 0
    day = today if days.get(today, 0) > 0 else today - dt.timedelta(days=1)
    while days.get(day, 0) > 0:
        current += 1
        day -= dt.timedelta(days=1)
    return current, longest


def summarize(user, years):
    today = dt.datetime.now(dt.timezone.utc).date()
    days = {}
    total_commits = 0
    for key, coll in years.items():
        if key == "last":
            continue
        total_commits += coll["totalCommitContributions"]
        for week in coll["contributionCalendar"]["weeks"]:
            for d in week["contributionDays"]:
                days[dt.date.fromisoformat(d["date"])] = d["contributionCount"]
    current, longest = streaks(days, today)

    langs = defaultdict(int)
    colors = {}
    stars = 0
    for repo in user["repositories"]["nodes"]:
        stars += repo["stargazerCount"]
        for edge in repo["languages"]["edges"]:
            name = edge["node"]["name"]
            langs[name] += edge["size"]
            colors[name] = edge["node"]["color"] or MUTED

    last = years["last"]
    return {
        "name": user["name"] or user["login"],
        "commits_year": last["totalCommitContributions"],
        "commits_total": total_commits,
        "contributions_year": last["contributionCalendar"]["totalContributions"],
        "prs": user["pullRequests"]["totalCount"],
        "repos": user["repositories"]["totalCount"],
        "stars": stars,
        "streak_current": current,
        "streak_longest": longest,
        "langs": sorted(langs.items(), key=lambda kv: -kv[1]),
        "lang_colors": colors,
        "calendar": last["contributionCalendar"]["weeks"],
        "updated": today,
    }


def frame(width, height, title, body):
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" '
        'viewBox="0 0 {w} {h}" role="img" aria-label="{t}">\n'
        "<title>{t}</title>\n"
        '<rect x="0.5" y="0.5" width="{w1}" height="{h1}" rx="6" '
        'fill="{bg}" stroke="{border}"/>\n'
        '<text x="25" y="35" fill="{title}" font-family="{font}" '
        'font-size="18" font-weight="600">{t}</text>\n'
        "{body}\n</svg>\n"
    ).format(w=width, h=height, w1=width - 1, h1=height - 1, t=escape(title),
             bg=BG, border=BORDER, title=TITLE, font=FONT, body=body)


def fmt(n):
    return "{:,}".format(n).replace(",", ".")


def stats_svg(s):
    items = [
        ("Commits no último ano", s["commits_year"]),
        ("Commits desde o início", s["commits_total"]),
        ("Contribuições no último ano", s["contributions_year"]),
        ("Pull requests", s["prs"]),
        ("Sequência atual (dias)", s["streak_current"]),
        ("Maior sequência (dias)", s["streak_longest"]),
        ("Repositórios", s["repos"]),
        ("Estrelas recebidas", s["stars"]),
    ]
    rows = []
    for i, (label, value) in enumerate(items):
        x = 25 + (i % 2) * 245
        y = 72 + (i // 2) * 30
        rows.append(
            '<circle cx="{cx}" cy="{cy}" r="4" fill="{accent}"/>'
            '<text x="{tx}" y="{y}" fill="{text}" font-family="{font}" font-size="13">{label}</text>'
            '<text x="{vx}" y="{y}" fill="{title}" font-family="{font}" font-size="13" '
            'font-weight="700" text-anchor="end">{value}</text>'.format(
                cx=x + 4, cy=y - 4, tx=x + 16, vx=x + 225, y=y, accent=ACCENT,
                text=TEXT, title=TITLE, font=FONT, label=escape(label), value=fmt(value)))
    rows.append(footer(s, 515, 200))
    return frame(515, 200, "Estatísticas de " + s["name"], "\n".join(rows))


def langs_svg(s, top=8):
    grand_total = sum(size for _, size in s["langs"]) or 1
    # Esconde linguagens com menos de 0,1% (aparecem como "0.0%").
    langs = [(n, size) for n, size in s["langs"] if size / grand_total >= 0.001][:top]
    total = sum(size for _, size in langs) or 1
    width, bar_w = 360, 310
    parts, x = [], 25.0
    parts.append('<clipPath id="bar"><rect x="25" y="52" width="%d" height="8" rx="4"/></clipPath>' % bar_w)
    parts.append('<g clip-path="url(#bar)">')
    for name, size in langs:
        w = bar_w * size / total
        parts.append('<rect x="%.2f" y="52" width="%.2f" height="8" fill="%s"/>'
                     % (x, w + 0.5, s["lang_colors"][name]))
        x += w
    parts.append("</g>")
    for i, (name, size) in enumerate(langs):
        cx = 25 + (i % 2) * 165
        cy = 88 + (i // 2) * 24
        parts.append(
            '<circle cx="{cx}" cy="{cy}" r="5" fill="{color}"/>'
            '<text x="{tx}" y="{ty}" fill="{text}" font-family="{font}" font-size="12">{name} '
            '<tspan fill="{muted}">{pct:.1f}%</tspan></text>'.format(
                cx=cx + 5, cy=cy - 4, tx=cx + 16, ty=cy, color=s["lang_colors"][name],
                text=TEXT, muted=MUTED, font=FONT, name=escape(name), pct=100.0 * size / total))
    if not langs:
        parts.append('<text x="25" y="100" fill="%s" font-family="%s" font-size="13">'
                     "Nenhuma linguagem encontrada ainda</text>" % (MUTED, FONT))
    parts.append(footer(s, width, 200))
    return frame(width, 200, "Linguagens mais usadas", "\n".join(parts))


def calendar_svg(s):
    weeks = s["calendar"]
    cell, gap, left, top = 11, 3, 45, 70
    width = left + len(weeks) * (cell + gap) + 20
    height = top + 7 * (cell + gap) + 40
    counts = [d["contributionCount"] for w in weeks for d in w["contributionDays"]]
    peak = max(counts) if counts else 0

    def level(n):
        if n == 0 or peak == 0:
            return 0
        return min(4, 1 + int(3 * n / peak))

    parts, last_month = [], None
    for wi, week in enumerate(weeks):
        x = left + wi * (cell + gap)
        first = dt.date.fromisoformat(week["contributionDays"][0]["date"])
        if first.month != last_month and wi < len(weeks) - 2:
            if last_month is not None or first.day <= 7:
                parts.append('<text x="%d" y="%d" fill="%s" font-family="%s" font-size="11">%s</text>'
                             % (x, top - 8, MUTED, FONT, MONTHS[first.month - 1]))
            last_month = first.month
        for d in week["contributionDays"]:
            y = top + d["weekday"] * (cell + gap)
            n = d["contributionCount"]
            parts.append('<rect x="%d" y="%d" width="%d" height="%d" rx="2" fill="%s">'
                         "<title>%s: %d contribuições</title></rect>"
                         % (x, y, cell, cell, CAL_LEVELS[level(n)], d["date"], n))
    for wd, label in ((1, "seg"), (3, "qua"), (5, "sex")):
        parts.append('<text x="12" y="%d" fill="%s" font-family="%s" font-size="11">%s</text>'
                     % (top + wd * (cell + gap) + 9, MUTED, FONT, label))
    # Legenda
    lx = width - 20 - 5 * (cell + gap) - 40
    ly = height - 22
    parts.append('<text x="%d" y="%d" fill="%s" font-family="%s" font-size="11" text-anchor="end">menos</text>'
                 % (lx - 6, ly + 9, MUTED, FONT))
    for i, color in enumerate(CAL_LEVELS):
        parts.append('<rect x="%d" y="%d" width="%d" height="%d" rx="2" fill="%s"/>'
                     % (lx + i * (cell + gap), ly, cell, cell, color))
    parts.append('<text x="%d" y="%d" fill="%s" font-family="%s" font-size="11">mais</text>'
                 % (lx + 5 * (cell + gap) + 4, ly + 9, MUTED, FONT))
    parts.append('<text x="25" y="%d" fill="%s" font-family="%s" font-size="11">atualizado em %s</text>'
                 % (ly + 9, MUTED, FONT, s["updated"].strftime("%d/%m/%Y")))
    title = "%s contribuições no último ano" % fmt(s["contributions_year"])
    return frame(width, height, title, "\n".join(parts))


def footer(s, width, height):
    return ('<text x="%d" y="%d" fill="%s" font-family="%s" font-size="10" text-anchor="end">'
            "atualizado em %s</text>" % (width - 15, height - 12, MUTED, FONT,
                                         s["updated"].strftime("%d/%m/%Y")))


def write(name, content):
    path = os.path.join(OUT_DIR, name)
    with open(path, "w", encoding="utf-8") as f:
        f.write(content)
    print("gerado", path)


def main():
    s = summarize(*fetch())
    write("stats.svg", stats_svg(s))
    write("langs.svg", langs_svg(s))
    write("calendar.svg", calendar_svg(s))


if __name__ == "__main__":
    main()
