"""Read the departure rows of the DART E005 form, including the previous 사외이사 title."""

import re
from datetime import date

from bs4 import BeautifulSoup


def director_departures(xml):
    soup = BeautifulSoup(xml, "xml")
    count = soup.find(attrs={"ACODE": "DSM_CNT"})
    rows = []
    for tr in soup.find_all("TR"):
        fields = {
            cell.get("ACODE") or cell.get("AUNIT"): cell.get_text(" ", strip=True)
            for cell in tr.find_all(["TE", "TU"], recursive=False)
        }
        name = fields.get("DSM_NM", "").strip()
        if not name or name == "-":
            continue
        raw = fields.get("DSM_GBN", "")
        if "해임" in raw:
            action = "해임"
        elif "사임" in raw:
            action = "사임"
        else:
            action = "중도퇴임"
        parts = re.findall(r"\d+", fields.get("TRM_END_DT", ""))
        when = None
        if len(parts) == 3:
            try:
                when = date(*map(int, parts)).isoformat()
            except ValueError:
                pass
        rows.append(
            {
                "name": name,
                "action": action,
                "term_end": when,
                "reported_as": raw,
                "reason": fields.get("DSM_RSN", ""),
            }
        )
    stated = count.get_text(strip=True) if count else ""
    ok = (stated in {"-", "0"} and not rows) or (
        stated.isdecimal() and int(stated) == len(rows)
    )
    return {"departures": rows, "review": not ok}
