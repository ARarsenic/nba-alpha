import logging

import requests
from bs4 import BeautifulSoup

from .teams import optional_code

logger = logging.getLogger(__name__)


def fetch_injuries() -> dict:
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
            abbr = optional_code(team_name)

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
