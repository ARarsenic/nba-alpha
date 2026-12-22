import logging
import re

import requests
from bs4 import BeautifulSoup

from .teams import optional_code

logger = logging.getLogger(__name__)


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


def fetch_lineups(target_date: str) -> dict:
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

            away_abbr = optional_code(away_team_name)
            home_abbr = optional_code(home_team_name)

            away_players = _players(lineup_div, "away")
            home_players = _players(lineup_div, "home")

            for team, players in ((away_abbr, away_players), (home_abbr, home_players)):
                if len(players) == 5 and len(set(players)) == 5:
                    lineups_dict[team] = players

    except (requests.RequestException, AttributeError, IndexError, ValueError) as e:
        logger.error(f"FantasyData Lineup Fetch Error: {e}")
    return lineups_dict
