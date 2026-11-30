import json
from pathlib import Path

import httpx
import pytest
from starlette.testclient import TestClient

from open_proxy_mcp.server import build_app
from open_proxy_mcp.services.kind_value_up_rosters import _parse

FIXTURES = Path(__file__).parent / "dart_responses/kind_value_up_list"


def test_kind_rosters_through_mcp(monkeypatch):
    requests = []

    async def post(self, url, *, data, **kwargs):
        kind = url.split("/")[-1].split(".")[0]
        requests.append(data)
        html = (FIXTURES / f"{kind}_{data['repIsuSrtCd']}.html").read_text()
        return httpx.Response(200, text=html, request=httpx.Request("POST", url))

    monkeypatch.setattr(httpx.AsyncClient, "post", post)
    with TestClient(build_app()) as client:
        def query(**args):
            result = client.post("/mcp?opendart=test", headers={
                "Host": "open-proxy-mcp.fly.dev", "Accept": "application/json, text/event-stream"},
                json={"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                      "params": {"name": "value_up", "arguments": {"format": "json", **args}}}).json()["result"]
            assert not result.get("isError"), result
            assert "display" not in result.get("structuredContent", {})
            return json.loads(result["content"][0]["text"])

        low = query(scope="low_pbr_list", company="052300", market="코스닥", year=2026)
        assert requests[-1]["marketType"] == "2"
        assert low["matched_rows"] == 1 and low["next_page"] is None
        row = low["rows"][0]
        assert (row["company"], row["published_on"], row["pbr_as_of"], row["pbr"]) == (
            "오션인더블유", "2026-11-02", "2026-10-22", "0.09")
        high = query(scope="high_dividend_list", company="000080", year=2025)
        assert requests[-1]["selYear"] == "2025"
        row = high["rows"][0]
        assert row["company"] == "하이트진로" and row["dividend_growth_pct"] == "0"
        assert row["filing_url"].endswith("20260327001254")
        assert query(scope="high_dividend_list", company="000080", page=2)["rows"] == []
        assert query(scope="high_dividend_list", company="999999")["matched_rows"] == 0
        assert query(scope="high_dividend_list", start_date="20250101")["status"] == "invalid"


def test_unreadable_list_does_not_claim_no_matches():
    with pytest.raises(ValueError):
        _parse("<html>서비스 점검</html>", "low_pbr_list", 1)
    html = (FIXTURES / "lowpbr_052300.html").read_text().replace("<em>1</em>", "<em>2</em>")
    with pytest.raises(ValueError):
        _parse(html, "low_pbr_list", 1)
