import io
import tempfile
import unittest
import xml.etree.ElementTree as ET
from datetime import date, timedelta
from contextlib import redirect_stdout
from pathlib import Path
from urllib.error import URLError

from scripts.update_profile import (
    activity_card, bilibili_card, contribution_days, original_projects,
    repository_cards, save_group, totals,
)


def repository(repo_id, owner, *, private=False, fork=False, stars=2):
    return {"id": repo_id, "owner": {"login": owner}, "private": private,
            "fork": fork, "stargazers_count": stars, "forks_count": 1,
            "name": "Example <& project", "full_name": f"{owner}/example",
            "language": "Python"}


class ProfileTests(unittest.TestCase):
    def test_combines_owners_without_private_fork_duplicate_or_unrelated_repos(self):
        personal = repository(1, "JoyinJoester", stars=3)
        org = repository(2, "monica-pass", stars=7)
        projects = original_projects([
            personal, org, org, repository(3, "Monica-Pass", fork=True),
            repository(4, "Monica-Pass", private=True), repository(5, "someone-else"),
        ])
        self.assertEqual(totals(projects), (2, 10, 2))

    def calendar(self, *, missing_label=False):
        rows = []
        for index in range(31):
            day = date(2026, 1, 1) + timedelta(days=index)
            label = "No contributions" if index == 0 else ("1,234 contributions" if index == 30 else "1 contribution")
            rows.append(f'<td id="day-{index}" data-date="{day}"></td>')
            if not (missing_label and index == 7):
                rows.append(f'<tool-tip for="day-{index}">{label} on a date.</tool-tip>')
        return "".join(reversed(rows))

    def test_public_calendar_sorts_dates_and_parses_zero_singular_and_commas(self):
        days = contribution_days(self.calendar())
        self.assertEqual(days[0], (date(2026, 1, 1), 0))
        self.assertEqual(days[1][1], 1)
        self.assertEqual(days[-1][1], 1234)

    def test_missing_activity_is_rejected_instead_of_counted_as_zero(self):
        with self.assertRaises(ValueError):
            contribution_days(self.calendar(missing_label=True))

    def test_cards_are_valid_svg_with_escaped_repository_names(self):
        cards = repository_cards([repository(1, "JoyinJoester")], "2026-12-01")
        cards["activity"] = activity_card([(date(2026, 1, 1) + timedelta(days=i), 0) for i in range(31)], "2026-12-01")
        for card in cards.values():
            self.assertEqual(ET.fromstring(card).tag, "{http://www.w3.org/2000/svg}svg")
        self.assertIn("Example &lt;&amp; project", cards["project-highlights.svg"])

    def test_bilibili_uses_real_level_and_rejects_missing_numbers(self):
        payload = {"code": 0, "data": {"follower": 75, "like_num": 287,
                   "archive_count": 1, "card": {"name": "Example", "level_info": {"current_level": 5}}}}
        self.assertIn(">5</text>", bilibili_card(payload, "2026-12-01"))
        payload["data"]["like_num"] = None
        with self.assertRaises(ValueError):
            bilibili_card(payload, "2026-12-01")

    def test_outage_keeps_existing_asset_and_fails_without_a_snapshot(self):
        def unavailable():
            raise URLError("offline")
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory)
            path = output / "test.svg"
            original = '<svg xmlns="http://www.w3.org/2000/svg"><title>Previous data</title></svg>'
            path.write_text(original, encoding="utf-8")
            with redirect_stdout(io.StringIO()) as log:
                save_group(output, ("test.svg",), unavailable)
            self.assertIn("Keeping previous test.svg", log.getvalue())
            self.assertEqual(path.read_text(encoding="utf-8"), original)
            with self.assertRaises(URLError):
                save_group(output, ("missing.svg",), unavailable)


if __name__ == "__main__":
    unittest.main()
