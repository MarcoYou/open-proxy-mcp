from datetime import date
from open_proxy_mcp.services.annual_governance import year_before
from open_proxy_mcp.services.director_departures import director_departures


def test_departures_use_the_exit_table_and_keep_the_stated_reason():
    data = director_departures("""<DOCUMENT><TE ACODE="DSM_CNT">2</TE><TABLE>
      <TR><TE ACODE="ELC_NM">선임만</TE></TR>
      <TR><TE ACODE="DSM_NM">갑</TE><TU AUNIT="DSM_GBN">자진사임</TU>
          <TE ACODE="DSM_RSN">분리선출 후 재선임</TE><TU AUNIT="TRM_END_DT">2026년 3월 2일</TU></TR>
      <TR><TE ACODE="DSM_NM">을</TE><TU AUNIT="DSM_GBN">해임</TU><TE ACODE="DSM_RSN">주총 결의</TE></TR>
      </TABLE></DOCUMENT>""")
    assert not data["review"]
    assert [(p["name"], p["action"], p["term_end"]) for p in data["departures"]] == [
        ("갑", "사임", "2026-03-02"),
        ("을", "해임", None),
    ]
    assert data["departures"][0]["reason"] == "분리선출 후 재선임"


def test_an_unreadable_exit_table_is_not_zero():
    assert director_departures('<DOCUMENT><TE ACODE="DSM_CNT">1</TE></DOCUMENT>') == {
        "review": True,
        "departures": [],
    }
    assert director_departures('<DOCUMENT><TE ACODE="DSM_CNT">-</TE></DOCUMENT>') == {
        "review": False,
        "departures": [],
    }
    assert year_before(date(2024, 2, 29)) == date(2023, 2, 28)


def test_annual_delta_requires_two_actual_scores_on_the_same_basis(pg17):
    import psycopg
    from psycopg.rows import dict_row
    from open_proxy_mcp.services.annual_governance import score_pair

    with psycopg.connect(pg17) as db, db.cursor(row_factory=dict_row) as cur:
        cur.execute("""CREATE TEMP TABLE opm_weekly_action_weeks
            (week_of date, observed_at date, formula text, evidence_rules text, letters_checked_at date);
            CREATE TEMP TABLE opm_weekly_action_scores (week_of date, formula text, company_key text, score numeric);
            CREATE TEMP TABLE opm_action_score_archive
            (source_date date, formula text, evidence_rules text, origin text, points jsonb);
            INSERT INTO opm_weekly_action_weeks VALUES ('2026-12-07','2026-12-07','b','rules',NULL),
              ('2025-12-08','2025-12-08','b','rules',NULL);
            INSERT INTO opm_weekly_action_scores VALUES ('2026-12-07','b','a',40),('2025-12-08','b','a',33),
              ('2026-12-07','b','b',50),('2026-12-07','b','c',60),('2026-12-07','b','d',70);
            INSERT INTO opm_action_score_archive VALUES
              ('2025-12-06','b','rules','current_inputs','{"b":{"score":30}}'),
              ('2025-12-06','b','old','saved_observation','{"c":{"score":20}}'),
              ('2025-12-06','b','rules','saved_observation','{"d":{"score":0}}')""")
        pairs, current, _ = score_pair(cur)
        assert current == "2026-12-07"
        assert {key: obs["delta"] for key, obs in pairs.items()} == {"a": 7, "d": 70}
