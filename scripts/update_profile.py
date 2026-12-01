"""Generate small, self-contained profile cards from public data only."""

from __future__ import annotations

import json
import re
import subprocess
import time
import xml.etree.ElementTree as ET
from datetime import date, datetime, timedelta, timezone
from html import escape
from html.parser import HTMLParser
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

USER = "JoyinJoester"
ORGANIZATION = "Monica-Pass"
BILIBILI_ID = "487993033"
OUTPUT = Path(__file__).resolve().parents[1] / "image" / "generated"
EXPECTED_ERRORS = (
    HTTPError, URLError, TimeoutError, ValueError, KeyError, TypeError,
    subprocess.CalledProcessError, subprocess.TimeoutExpired,
)


def fetch_public(url: str) -> str:
    """Use anonymous requests so published data cannot reveal private activity."""
    request = Request(url, headers={
        "User-Agent": "Mozilla/5.0 JoyinJoester-profile",
        "Accept-Language": "en-US",
    })
    for attempt in range(3):
        try:
            with urlopen(request, timeout=30) as response:
                return response.read().decode("utf-8")
        except (HTTPError, URLError, TimeoutError):
            if attempt == 2:
                raise
            time.sleep(2 ** attempt)
    raise RuntimeError("Unreachable request state")


def github_repositories(endpoint: str) -> list[dict]:
    result = subprocess.run(
        ["gh", "api", "--paginate", "--slurp", endpoint],
        check=True, capture_output=True, text=True, encoding="utf-8", timeout=120,
    )
    return [repository for page in json.loads(result.stdout) for repository in page]


def original_projects(repositories: list[dict]) -> list[dict]:
    """Deduplicate by GitHub ID and count only the two owners' public originals."""
    owners = {USER.casefold(), ORGANIZATION.casefold()}
    projects = {
        repo["id"]: repo for repo in repositories
        if repo["owner"]["login"].casefold() in owners
        and repo["private"] is False and repo["fork"] is False
    }
    return list(projects.values())


def totals(projects: list[dict]) -> tuple[int, int, int]:
    return (
        len(projects),
        sum(repo["stargazers_count"] for repo in projects),
        sum(repo["forks_count"] for repo in projects),
    )


def text(x: float, y: float, value: object, size: int = 14,
         color: str = "#c9d1d9", anchor: str = "start") -> str:
    return (f'<text x="{x:g}" y="{y:g}" font-size="{size}" '
            f'fill="{color}" text-anchor="{anchor}">{escape(str(value))}</text>')


def svg(width: int, height: int, title: str, content: list[str], stamp: str) -> str:
    return "\n".join([
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
        f'viewBox="0 0 {width} {height}" role="img" aria-labelledby="title">',
        f'<title id="title">{escape(title)}</title>',
        '<g font-family="Segoe UI, Ubuntu, Arial, sans-serif">',
        f'<rect x="0.5" y="0.5" width="{width - 1}" height="{height - 1}" '
        'rx="12" fill="#151321" stroke="#303044"/>',
        text(24, 35, title, 18, "#c4a7ff"),
        *content,
        text(24, height - 17, f"Updated {stamp} UTC", 11, "#9090a5"),
        '</g></svg>\n',
    ])


def repository_cards(projects: list[dict], stamp: str) -> dict[str, str]:
    count, stars, forks = totals(projects)
    content = [text(24, 58, "Public projects across both accounts", 12, "#9090a5")]
    for x, value, label in [(24, stars, "Stars"), (185, count, "Projects"), (345, forks, "Forks")]:
        content += [text(x, 105, f"{value:,}", 30, "#70e1df"), text(x, 127, label, 13)]
    content.append('<path d="M24 148H476" stroke="#303044"/>')
    for x, label in [(24, "Owner"), (285, "Projects"), (375, "Stars"), (465, "Forks")]:
        content.append(text(x, 173, label, 12, "#9090a5", "start" if x == 24 else "end"))
    for y, owner in [(198, USER), (224, ORGANIZATION)]:
        owned = [repo for repo in projects if repo["owner"]["login"].casefold() == owner.casefold()]
        content.append(text(24, y, owner, 14))
        for x, value in zip((285, 375, 465), totals(owned)):
            content.append(text(x, y, f"{value:,}", 14, anchor="end"))
    content.append(text(24, 253, "Public, non-fork repositories only", 11, "#9090a5"))
    cards = {"github-stats.svg": svg(500, 300, f"{USER} + {ORGANIZATION}", content, stamp)}

    highlights = [text(24, 59, "Most starred projects across both accounts", 13, "#9090a5")]
    ranked = sorted(projects, key=lambda repo: (-repo["stargazers_count"], repo["full_name"]))[:3]
    for index, repo in enumerate(ranked):
        x = 24 + index * 326
        highlights += [
            f'<rect x="{x}" y="78" width="302" height="126" rx="8" fill="#1d1b2b"/>',
            text(x + 16, 104, repo["owner"]["login"], 12, "#9090a5"),
            text(x + 16, 132, repo["name"] if len(repo["name"]) <= 27 else repo["name"][:26] + "…", 17, "#c4a7ff"),
            text(x + 16, 163, f'{repo["stargazers_count"]:,} stars  /  {repo["forks_count"]:,} forks', 15, "#70e1df"),
            text(x + 16, 187, repo["language"] or "Other", 12, "#9090a5"),
        ]
    cards["project-highlights.svg"] = svg(1000, 244, "Project highlights", highlights, stamp)
    return cards


class ContributionParser(HTMLParser):
    """Read GitHub's public calendar cells and their accessible count labels."""

    def __init__(self) -> None:
        super().__init__()
        self.cells: dict[str, str] = {}
        self.labels: dict[str, str] = {}
        self.current_label: str | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attributes = dict(attrs)
        if attributes.get("data-date") and attributes.get("id"):
            self.cells[attributes["id"]] = attributes["data-date"]
        if tag == "tool-tip" and attributes.get("for"):
            self.current_label = attributes["for"]
            self.labels[self.current_label] = ""

    def handle_data(self, data: str) -> None:
        if self.current_label:
            self.labels[self.current_label] += data

    def handle_endtag(self, tag: str) -> None:
        if tag == "tool-tip":
            self.current_label = None


def contribution_days(html: str) -> list[tuple[date, int]]:
    parser = ContributionParser()
    parser.feed(html)
    days = []
    for cell_id, day in parser.cells.items():
        match = re.match(r"\s*(No|[\d,]+) contributions?\b", parser.labels.get(cell_id, ""))
        if not match:
            raise ValueError(f"Missing public contribution count for {day}")
        count = 0 if match[1] == "No" else int(match[1].replace(",", ""))
        days.append((date.fromisoformat(day), count))
    days.sort()
    if len(days) < 31 or any(right[0] - left[0] != timedelta(days=1) for left, right in zip(days, days[1:])):
        raise ValueError("Incomplete public contribution calendar")
    return days


def activity_card(days: list[tuple[date, int]], stamp: str) -> str:
    recent = days[-31:]
    ceiling = max(4, ((max(count for _, count in recent) + 3) // 4) * 4)
    content = [text(24, 61, f'{sum(count for _, count in recent):,} contributions in the last 31 days', 14, "#70e1df")]
    for index in range(5):
        y = 205 - index * 30
        content += [
            f'<path d="M64 {y}H972" stroke="#303044"/>',
            text(52, y + 4, ceiling * index // 4, 11, "#9090a5", "end"),
        ]
    points = [(64 + index * 908 / 30, 205 - count / ceiling * 120) for index, (_, count) in enumerate(recent)]
    coordinates = " ".join(f"{x:.1f},{y:.1f}" for x, y in points)
    content += [
        f'<polygon points="64,205 {coordinates} 972,205" fill="#70e1df" opacity="0.10"/>',
        f'<polyline points="{coordinates}" fill="none" stroke="#70e1df" stroke-width="2.5" stroke-linejoin="round"/>',
    ]
    for index, ((day, count), (x, y)) in enumerate(zip(recent, points)):
        content.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="3" fill="#c4a7ff"><title>{day}: {count} contributions</title></circle>')
        if index % 5 == 0:
            content.append(text(x, 227, day.strftime("%m-%d"), 11, "#9090a5", "middle"))
    content.append(text(24, 254, "Personal activity across GitHub, including eligible Monica-Pass contributions", 12, "#9090a5"))
    return svg(1000, 294, f"{USER} · Contribution activity", content, stamp)


def bilibili_card(payload: dict, stamp: str) -> str:
    if payload["code"] != 0:
        raise ValueError(f'Bilibili API returned code {payload["code"]}')
    data = payload["data"]
    card = data["card"]
    values = [data["follower"], data["like_num"], data["archive_count"], card["level_info"]["current_level"]]
    if any(type(value) is not int or value < 0 for value in values):
        raise ValueError("Bilibili returned incomplete statistics")
    content = [text(24, 61, f'UID {BILIBILI_ID}', 12, "#9090a5")]
    for (x, y, label), value in zip([(24, 111, "Followers"), (270, 111, "Likes"), (24, 204, "Videos"), (270, 204, "Level")], values):
        content += [text(x, y, f"{value:,}", 30, "#70e1df"), text(x, y + 24, label, 13)]
    return svg(500, 300, f'{card["name"]} · Bilibili', content, stamp)


def save_group(output: Path, names: tuple[str, ...], generate) -> None:
    """A failed source keeps its last successful snapshot and update date."""
    try:
        cards = generate()
        if set(cards) != set(names):
            raise ValueError("Unexpected generated filenames")
        for content in cards.values():
            if ET.fromstring(content).tag != "{http://www.w3.org/2000/svg}svg":
                raise ValueError("Generated content is not SVG")
    except EXPECTED_ERRORS as error:
        if not all((output / name).is_file() for name in names):
            raise
        print(f"::warning::Keeping previous {', '.join(names)}: {type(error).__name__}")
        return
    output.mkdir(parents=True, exist_ok=True)
    for name, content in cards.items():
        path = output / name
        temporary = path.with_suffix(".tmp")
        temporary.write_text(content, encoding="utf-8", newline="\n")
        temporary.replace(path)
        print(f"Updated {name} ({path.stat().st_size:,} bytes)")


def main() -> None:
    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%d")

    def projects() -> dict[str, str]:
        repositories = github_repositories(f"users/{USER}/repos?type=owner&per_page=100")
        repositories += github_repositories(f"orgs/{ORGANIZATION}/repos?type=public&per_page=100")
        return repository_cards(original_projects(repositories), stamp)

    save_group(OUTPUT, ("github-stats.svg", "project-highlights.svg"), projects)
    save_group(OUTPUT, ("activity.svg",), lambda: {
        "activity.svg": activity_card(contribution_days(fetch_public(f"https://github.com/users/{USER}/contributions")), stamp),
    })
    save_group(OUTPUT, ("bilibili.svg",), lambda: {
        "bilibili.svg": bilibili_card(json.loads(fetch_public(f"https://api.bilibili.com/x/web-interface/card?mid={BILIBILI_ID}")), stamp),
    })


if __name__ == "__main__":
    main()
