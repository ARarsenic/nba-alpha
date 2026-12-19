import logging
import re
from urllib.parse import urljoin, urlsplit

import requests
from bs4 import BeautifulSoup

from .teams import team_code

logger = logging.getLogger(__name__)


def _abbr(name):
    try:
        return team_code(name)
    except ValueError:
        return name


def _players(lineup_div, side):
    side_div = lineup_div.find("div", class_=side)
    if not side_div:
        return []
    players = []
    for p_div in side_div.find_all("div", class_="text-nowrap"):
        # Stop once we hit the "Injuries" section header
        strong = p_div.find("strong")
        if strong and "injuries" in strong.get_text(strip=True).lower():
            break
        a_tag = p_div.find("a")
        if a_tag:
            p_name = a_tag.get_text(strip=True)
            if p_name:
                players.append(p_name)
    return players


def _fetch_fantasydata_lineups(target_date: str) -> dict:
    url = f"https://fantasydata.com/nba/starting-lineups?date={target_date}"
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/91.0.4472.124 Safari/537.36"
    }
    lineups_dict = {}
    try:
        resp = requests.get(url, headers=headers, timeout=15)
        resp.raise_for_status()
        soup = BeautifulSoup(resp.text, "html.parser")

        games = soup.find_all("div", class_=lambda c: c and "game" in c.lower())
        for game in games:
            header = game.find("div", class_="header")
            if not header:
                continue

            match_text = header.get_text(separator=" ", strip=True)
            split_at = match_text.split("@")
            if len(split_at) < 2:
                continue

            away_team_name = split_at[0].strip()
            home_part = split_at[1]

            # Extract home team name by removing the time (e.g. "Hornets 7:00 PM")
            time_match = re.search(r"\d{1,2}:\d{2}\s*[AP]M", home_part)
            if time_match:
                home_team_name = home_part[: time_match.start()].strip()
            else:
                home_team_name = home_part.strip()

            lineup_div = game.find("div", class_="lineup")
            if not lineup_div:
                continue

            away_abbr = _abbr(away_team_name)
            home_abbr = _abbr(home_team_name)

            away_players = _players(lineup_div, "away")
            home_players = _players(lineup_div, "home")

            for team, players in ((away_abbr, away_players), (home_abbr, home_players)):
                if len(players) == 5 and len(set(players)) == 5:
                    lineups_dict[team] = players

    except (requests.RequestException, AttributeError, IndexError, ValueError) as e:
        logger.error(f"FantasyData Lineup Fetch Error: {e}")
    return lineups_dict


def _fetch_cbs_injuries() -> dict:
    base_url = "https://www.cbssports.com"
    injuries_url = f"{base_url}/nba/injuries/"
    headers = {"User-Agent": "Mozilla/5.0"}
    league_report = {}
    try:
        res = requests.get(injuries_url, headers=headers, timeout=10)
        res.raise_for_status()
        soup = BeautifulSoup(res.text, "html.parser")

        teams = soup.find_all("div", class_="TableBaseWrapper")
        if not teams:
            return {}

        for team in teams:
            team_span = team.find("span", class_="TeamName")
            if not team_span:
                continue
            team_name = team_span.get_text(separator=" ", strip=True)
            abbr = _abbr(team_name)

            table = team.find("table", class_="TableBase-table")
            if not table or not table.tbody:
                continue
            headers = [th.get_text(" ", strip=True) for th in table.find_all("th")]
            if "Player" not in headers or not {"Injury Status", "Status"}.intersection(
                headers
            ):
                continue
            injuries = []
            for row in table.tbody.find_all("tr"):
                cells = dict(zip(headers, row.find_all("td")))
                player = cells.get("Player")
                status = cells.get("Injury Status") or cells.get("Status")
                if not player or not status:
                    break
                name = (player.select_one(".CellPlayerName--long") or player).get_text(
                    " ", strip=True
                )
                state = status.get_text(" ", strip=True)
                if not name or not state:
                    break
                injuries.append(
                    {
                        "player": name,
                        "status": state,
                        "reason": cells["Injury"].get_text(" ", strip=True)
                        if "Injury" in cells
                        else None,
                    }
                )
            else:
                if injuries:
                    league_report[abbr] = injuries
    except (requests.RequestException, AttributeError, IndexError, ValueError) as e:
        logger.error(f"CBS Injury Fetch Error: {e}")
    return league_report


CTG_HOST = "cleaningtheglass.com"
CTG_BASE = f"https://{CTG_HOST}"


def _ctg_page(url: str, cookie: str, timeout: int):
    # The www redirect strips the session cookie. Authenticate only on the canonical host.
    parts = urlsplit(url)
    if parts.scheme != "https" or parts.netloc not in (CTG_HOST, f"www.{CTG_HOST}"):
        raise ValueError("Unexpected CTG origin")
    response = requests.get(
        parts._replace(netloc=CTG_HOST).geturl(),
        headers={"User-Agent": "Mozilla/5.0"},
        cookies={"sessionid": cookie},
        timeout=timeout,
        allow_redirects=False,
    )
    response.raise_for_status()
    if response.is_redirect:
        raise ValueError("Unexpected CTG redirect")
    return BeautifulSoup(response.text, "html.parser")


def _fetch_cleaning_the_glass(target_date: str, cookie: str) -> list:
    url = f"{CTG_BASE}/stats/games?date={target_date}"
    all_games = []
    try:
        soup = _ctg_page(url, cookie, timeout=15)
        game_cards = soup.find_all("div", class_="card game")
        for card in game_cards:
            table = card.find("table", class_="unplayed")
            if not table:
                continue
            tbody = table.find("tbody")
            if not tbody:
                continue

            teams_data = []
            preview_url = None
            for row in tbody.find_all("tr"):
                team_td = row.find("td", class_="team_name")
                if team_td:
                    team_name = team_td.get_text(strip=True)
                    stats = row.find_all("td", class_="stat")
                    if len(stats) >= 7:
                        teams_data.append(
                            {
                                "team": _abbr(team_name),
                                "days_rest": stats[0].get_text(strip=True),
                                "record": {
                                    "overall": f"{stats[1].get_text(strip=True)}-{stats[2].get_text(strip=True)}",
                                    "home": f"{stats[3].get_text(strip=True)}-{stats[4].get_text(strip=True)}",
                                    "away": f"{stats[5].get_text(strip=True)}-{stats[6].get_text(strip=True)}",
                                },
                            }
                        )
                period_td = row.find("td", class_="period_string")
                if period_td:
                    a_tag = period_td.find("a", href=True)
                    if a_tag and "game_preview" in a_tag["href"]:
                        preview_url = urljoin(CTG_BASE, a_tag["href"])
            if teams_data and preview_url:
                all_games.append({"teams": teams_data, "preview_url": preview_url})
    except (requests.RequestException, AttributeError, IndexError, ValueError) as e:
        logger.error(f"CleaningTheGlass Fetch Error: {e}")
    return all_games


def _extract_preview_tables(soup, title_keyword):
    h2 = soup.find("h2", string=lambda x: x and title_keyword in x)
    if not h2:
        return {}
    section = h2.find_parent("div", class_="content_section")
    data = {}
    if section:
        tables = section.find_all("table", class_="stat_table")
        for table in tables:
            # 1) Parse headers dynamically
            thead = table.find("thead")
            header_names = []
            if thead:
                header_rows = thead.find_all("tr")
                if header_rows:
                    last_header_row = header_rows[-1]
                    for th in last_header_row.find_all("th"):
                        txt = th.get_text(separator=" ", strip=True)
                        if txt:  # Skip empty headers
                            header_names.append(txt)

            # 2) Parse data rows
            tbody = table.find("tbody")
            rows = tbody.find_all("tr") if tbody else table.find_all("tr")
            for row in rows:
                cells = row.find_all("td")
                if not cells:
                    continue
                team = cells[0].get_text(strip=True)
                # Ignore spacer rows
                if not team and "spacer" in cells[0].get("class", []):
                    continue

                if team:
                    val_cells = [
                        v for v in cells[1:] if "spacer" not in v.get("class", [])
                    ]

                    # If columns align nicely with headers (2 cells for every 1 header: Rank/Value)
                    if header_names and len(val_cells) == len(header_names) * 2:
                        team_data = {}
                        for i, h_name in enumerate(header_names):
                            # Deduplicate header names if they appear twice (e.g. Pts/Play)
                            unique_h = h_name
                            counter = 1
                            while unique_h in team_data:
                                counter += 1
                                unique_h = f"{h_name}_{counter}"

                            rank = val_cells[i * 2].get_text(strip=True)
                            val = val_cells[i * 2 + 1].get_text(strip=True)
                            team_data[unique_h] = {"value": val, "rank": rank}
                        data[team] = team_data
                    else:
                        # Fallback to flat list
                        data[team] = [v.get_text(strip=True) for v in val_cells]
    return data


PREVIEW_SECTIONS = {
    "four_factors": "Four Factors",
    "shooting_frequency": "Shooting: Frequency",
    "shooting_accuracy": "Shooting: Accuracy",
    "halfcourt_putbacks": "Halfcourt and Putbacks",
    "transition": "Transition",
}


def _fetch_game_preview_stats(url: str, cookie: str) -> dict:
    results = {}
    try:
        soup = _ctg_page(url, cookie, timeout=10)

        for key, title in PREVIEW_SECTIONS.items():
            stats = _extract_preview_tables(soup, title)
            if stats:
                results[key] = stats
        if (
            len(results) < len(PREVIEW_SECTIONS)
            and "subscribers only"
            in " ".join(soup.stripped_strings).replace(chr(160), " ").lower()
        ):
            logger.warning(
                "CTG preview has restricted sections. Check session and subscription."
            )
    except (requests.RequestException, AttributeError, IndexError, ValueError) as e:
        logger.error(f"Game Preview Fetch Error for {url}: {e}")
    return results


class Intelligence:
    """One snapshot per pipeline run. Never reuse yesterday's reports."""

    def __init__(self, day, cookie):
        self.day = day
        self.cookie = cookie
        self.injuries = _fetch_cbs_injuries()
        self.lineups = _fetch_fantasydata_lineups(day)
        self.previews = _fetch_cleaning_the_glass(day, cookie) if cookie else []

    def for_game(self, game):
        if game.day != self.day:
            raise ValueError("Fixture and report dates differ")
        teams = (game.away, game.home)
        report = {
            "injuries": {t: self.injuries.get(t) for t in teams},
            "lineups": {t: self.lineups.get(t) for t in teams},
        }
        for card in self.previews:
            if {t["team"] for t in card["teams"]} == set(teams):
                report["records"] = card["teams"]
                report.update(
                    _fetch_game_preview_stats(card["preview_url"], self.cookie)
                )
                break
        return report


def validate_report(game, report, *, ctg_enabled=False):
    """Require either injury coverage or complete lineups for both teams."""
    teams = (game.away, game.home)
    injuries = report["injuries"]
    lineups = report.get("lineups", {})
    missing_injuries = [t for t in teams if injuries.get(t) is None]
    missing_lineups = [t for t in teams if len(lineups.get(t) or []) != 5]
    if missing_injuries or missing_lineups:
        logger.warning(
            "%s | Missing injuries: %s | Missing projected starters: %s",
            game.name,
            missing_injuries,
            missing_lineups,
        )
    if missing_injuries and missing_lineups:
        raise ValueError("Insufficient injury and lineup coverage")
    if ctg_enabled:
        missing = [key for key in ("records", *PREVIEW_SECTIONS) if not report.get(key)]
        if missing:
            logger.warning(
                "%s | Missing optional CTG data: %s", game.name, ", ".join(missing)
            )
    logger.info(
        "%s | Injuries: %s | Projected starters: %s | CTG sections: %d/%d",
        game.name,
        [len(injuries[t]) if t not in missing_injuries else None for t in teams],
        [len(lineups.get(t) or []) for t in teams],
        sum(bool(report.get(key)) for key in PREVIEW_SECTIONS),
        len(PREVIEW_SECTIONS),
    )
