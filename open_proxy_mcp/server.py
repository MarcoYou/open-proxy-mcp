"""OpenProxy MCP 서버 — MCPServer 진입점"""

import argparse
import faulthandler
import hmac
import logging
import os
import re
import signal
import sys
import time
from mcp.server.mcpserver import MCPServer
from mcp.server.transport_security import TransportSecuritySettings
from open_proxy_mcp.capture import CaptureMiddleware
from open_proxy_mcp.maintenance import AdmissionMiddleware, install_listen_drain, maintenance, note_rpc
from open_proxy_mcp.prompts import register_all_prompts
from open_proxy_mcp.extensions import load_extensions
from open_proxy_mcp.resources import register_all_resources
from open_proxy_mcp.tools import register_all_tools
from open_proxy_mcp.tools._charts import CHART_URIS, VALUE_UP_URIS, chart_apps
from open_proxy_mcp.services.widget_views import DISPLAY_TOOLS, offer_view


#: 사용자 DART 키는 쿼리스트링(`?opendart=`)으로 들어온다. uvicorn 액세스 로그는 요청 라인을
#: 통째로 찍으므로 그대로 두면 배포 로그에 유저 키가 평문으로 쌓인다(260806 실측 확인).
#: 로그 자체는 운영 진단에 쓰이므로 끄지 않고 값만 가린다.
_API_KEY_IN_URL = re.compile(r"((?:opendart|crtfc_key)=)[^&\s\"']+")


class RedactApiKey(logging.Filter):
    """로그 레코드에서 URL 안의 API 키 값을 가린다. 메시지·인자 양쪽을 본다."""

    def filter(self, record: logging.LogRecord) -> bool:  # noqa: A003
        if isinstance(record.msg, str):
            record.msg = _API_KEY_IN_URL.sub(r"\1***", record.msg)
        if isinstance(record.args, tuple):
            record.args = tuple(
                _API_KEY_IN_URL.sub(r"\1***", a) if isinstance(a, str) else a
                for a in record.args
            )
        return True


def install_api_key_redaction() -> None:
    """액세스 로그를 내보내는 로거 전부에 마스킹 필터를 건다.

    uvicorn 은 로거를 자체 설정으로 다시 세우므로 `uvicorn.run` **직전**에 걸어야 한다.
    필터는 핸들러가 아니라 로거에 달아, 핸들러가 나중에 바뀌어도 살아남게 한다.
    """
    redactor = RedactApiKey()
    for name in ("uvicorn.access", "uvicorn.error", "uvicorn"):
        logger = logging.getLogger(name)
        if not any(isinstance(f, RedactApiKey) for f in logger.filters):
            logger.addFilter(redactor)


def _opm_version() -> str:
    """**설치된 배포판**의 버전(pyproject 파일이 아니라 메타데이터). 못 읽으면 빈 문자열."""
    try:
        from importlib.metadata import version
        return version("open-proxy-mcp")
    except Exception:
        return ""


#: 이 시간을 넘는 tool 호출은 WARNING 으로 남긴다. fly 헬스체크 timeout 이 15초라, 동기 파싱이 이벤트 루프를
#: 이만큼 붙잡으면 그 머신이 critical 로 보인다(260907 hang — 무엇이 돌았는지 볼 기록이 없어 원인을 못 잡았다).
_SLOW_TOOL_SEC = float(os.environ.get("OPM_SLOW_TOOL_SEC", "10"))
_tool_log = logging.getLogger("opm.tool")


class TimedMCPServer(MCPServer):
    """tool 호출마다 벽시계·CPU 시간을 로그에 남기는 MCPServer.

    SDK 의 lowlevel 핸들러가 `self.call_tool` 을 호출 시점에 찾으므로 서브클래스로 덮으면 모든 tool 이 거친다.
    인자 값은 남기지 않는다(회사명 등 사용자 조회 내용 — 규칙 10) — 인자 **이름**만 남긴다. CPU 시간은
    프로세스 전체(`time.process_time`)라 동시 호출이 겹치면 과대평가되지만, 「벽시계 ≈ CPU」면 루프가 동기
    작업에 묶였다는 뜻이고 「벽시계 ≫ CPU」면 I/O 대기라는 것은 그대로 읽을 수 있다.
    """

    async def call_tool(self, name, arguments, context=None):
        t0, c0 = time.perf_counter(), time.process_time()
        try:
            result = await super().call_tool(name, arguments, context)
            if name not in DISPLAY_TOOLS:
                offer_view(result)
            return result
        finally:
            wall, cpu = time.perf_counter() - t0, time.process_time() - c0
            keys = ",".join(sorted((arguments or {}).keys()))
            if wall >= _SLOW_TOOL_SEC:
                _tool_log.warning("slow tool=%s wall=%.1fs cpu=%.1fs args=[%s]", name, wall, cpu, keys)
            else:
                _tool_log.info("tool=%s wall=%.2fs cpu=%.2fs args=[%s]", name, wall, cpu, keys)


def build_mcp() -> MCPServer:
    """Build the single supported MCP tool surface."""
    # 이 이름이 클라이언트 커넥터 목록에 뜨고, MCP 양식(prompt)의 슬래시 명령
    # `/mcp__<서버이름>__<양식이름>` 가운데 자리에도 들어간다 — 짧을수록 부르기 쉽다.
    # fly 앱 이름(=URL `open-proxy-mcp.fly.dev`)과 레포명은 그대로 둔다.
    mcp = TimedMCPServer(
        "openproxy",
        description=(
            "한국거래소 지정 저PBR 기업, 주가누르기방지법의 예외 기준에 걸친 기업과 최대주주·승계 공시를 조회합니다. "
            "한국·미국 기업의 재무, 지배구조, 투자자·고객·공급망을 원문과 함께 보여줍니다. "
            "Korean DART and US SEC filings, KRX screens, investors and customers, cloud payments, markets, financials and governance."
        ),
        # 2.0 은 SDK 버전을 자동으로 안 채운다(기본값 ""). 빈 값보다는 **OPM 자신의 버전**이
        # 유용하다 — 클라이언트가 「어느 OPM 이 답했나」를 알 수 있다. 종전 1.x 는 여기에
        # SDK 버전(1.26.0 등)을 넣었는데, 그건 우리 릴리스와 무관한 값이었다.
        version=_opm_version(),
        extensions=[chart_apps()],
        # 여기엔 **도구를 가로지르는 규칙만** 둔다. 도구 하나로 표현되는 것은 그 도구의
        # description 에 있어야 한다(설명 총 23,673자가 이미 컨텍스트에 있다).
        # 실측값(후보 수·회사명·종목코드)은 절대 넣지 않는다 — 등록부가 바뀌면 조용히 썩는다.
        instructions=(
            "Analyze Korean DART and US SEC filings, investments, cloud contracts, markets and governance. Natural-language questions "
            "work — you don't need tool names. Answer in the user's language.\n\n"
            "For Korean listed companies' IR materials, investor presentations, earnings release PDFs, and follow-up "
            "questions about segment results in those slides, use ir_materials. For a follow-up carry forward the "
            "same issuer and document, inspect the relevant page, and cite its page-specific URL.\n\n"
            "For past-year Korean governance risk increases or governance issues, call screen_shareholder_risk(period=year) once for the evidence timeline including independent director resignations and dismissals. For weekly Korean shareholder activism risk, biggest week-over-week increases or the supporting public letters and filings, open screen_shareholder_risk directly. For multiple named companies call it once with companies in request order. "
            "For Korean stock valuation tax questions about candidate issuers, their largest holders or net asset values, open screen_low_pbr(scope=tax_candidates) first. For exchange-designated Korean low-PBR companies, call screen_low_pbr(scope=krx_designated) in the first answer for the clickable KIND roster. For companies that barely clear the Korean stock valuation tax exception, call screen_low_pbr(scope=tax_borderline) for the distinct evidence-based estimate. "
            "For a comparison of annual financials, shareholder returns or multiples of several Korean companies, open display_chart once with kind=peer_financials and all companies. Include valuation=true for multiples. Use one comparative widget. For tables or intermediate screening call financial_metrics(companies=[...]) for up to six companies per batch. If a comparison would duplicate a displayed widget, use a table in the answer. "
            "For a multi-stage Korean equity screen, collect the actual successive counts and final tickers, then open display_chart with query.kind=screening_funnel in the same answer. Omit unmeasured counts of missing data. Reuse already measured stages to redisplay the same screen; do not rerun the screen. For trailing PBR and PER, use price_multiple_data(scope=screen, tickers=[...]) in groups of up to 30. Forward multiples use forward_estimates_data. "
            "For a corporate control contest chronology spanning ownership, tender offers, equity issues, lawsuits, proxies and meetings, open display_chart with query.kind=governance_timeline first. A meeting is one event within that chronology. Use the agenda view only when the user explicitly asks for meeting details. For product supply chains, who supplies equipment or where a manufacturer sells a product, open display_chart with query.kind=supply_chain, company or brand and product on the first turn. Keep company anchored to the manufacturer or buyer named by the user. Pass an explicitly named second anchor as related_company and a requested counterparty country as counterparty_country. Render one supplier-to-buyer diagram. Use filings to research counterparties without opening a separate financing widget for them. "
            "For who funds a company, who it makes money from, its named investors and customers, who pays for servers or circular financing, call company_money_flows with the central company on the first turn, even if no other company or chart is mentioned. It searches both parties and returns the clickable widget in the same call. Use us_filings for follow-up evidence, and display_chart only for a custom selection of verified edges. For agendas and shareholder proposals use meeting_agenda directly. For charter changes use display_chart with query kind charter. "
            "Display the returned interactive view directly, even when the user does not mention a widget or chart. "
            "Use the voting advice tools for a voting analysis. For voting advice on two or more issuers, start with proxy_advice_portfolio for the whole list. "
            "Apply the requested stance and firmness to the whole portfolio in the first call. Leave batch_id unset on the first call so a matching unfinished portfolio can resume. For a long roster, if this host offers parallel model tasks, assign disjoint issuer offsets to those tasks using the same batch_id and continue_analysis=false, then compare. When parallel work is unavailable, proceed sequentially in roster order. A request for the whole list already chooses the scope. Do not ask whether to continue, how to divide the list, or which company to do next. Respect explicit stops and host approval prompts. For extraordinary meetings set meeting_type=extraordinary and omit year unless the user gave one. Read the evidence and rules returned for each issuer. Continue in the same turn. As soon as one issuer is ready, submit that issuer's ballots, filing receipt and reasoning "
            "in portfolio finish using the same batch_id and continue_analysis=true for large lists. That call checkpoints the issuer and returns the next issuer’s evidence. Submit the next judgments in this turn until all issuers are accounted for. "
            "If the receipts are known, finish needs no prior records. Use compare for completed reports: if the user gives a comparison number, pass it as batch_id and open the full roster directly. "
            "Show the final native portfolio widget before answering. Never count a prepared meeting as a recommendation.\n\n"
            "For charter changes, historical stock returns versus an index, cash flow or net cash trends, call display_chart with the matching query to show the data in one call. For US share-class dividend rights and repurchase execution versus authorization use us_filings topic=analysis analysis=capital_returns. For management outlook versus the prior period and beneficial ownership changes use us_filings topic=analysis, with dated evidence for each claim. For SEC financial notes use us_filings topic=section with keyword for topics, counterparties, numbers or tagged disclosures. Use section and subsection for known headings or numbered footnotes. For US SEC filing delays, source documents or the evidence behind the previous earnings figure, call us_filings with the same issuer and SEC period or accession. For comparisons of US market indices, weekly stocks and Treasury yields, or inflation and policy rates, call us_market once with scope=us_compare and comma-separated company symbols. For a trailing one-month price comparison, send since=1m; leave as_of empty unless the user named a date. OPM selects the common close dates. Do not calculate these dates in chat. Use ^GSPC,^IXIC for S&P 500 and Nasdaq, ^GSPC,^TNX for market and yield, CPI_YOY,FEDFUNDS for inflation and the effective funds rate. Return the combined interactive view on the first answer. Single US macro series use trading_data scope=macro. For US company earnings (including NVIDIA), US stock prices, indices and US Treasury market yields, call us_market directly to return the figures, their sources and the interactive view without a separate chart request. For a Korean company's quarterly revenue or operating income trend, call quarterly_earnings directly on the first turn even without a chart request. Pass only company for a default latest trend. Choose operating_margin only when the user asks for profit margin explicitly. For two or more individual stock returns use compare_stock_returns once. For market-wide voluntary resignations and separate audit committee elections use screen_audit_reelections. For annual ROE use display_chart with annual_roe. For files return their source link directly. If the result includes display, call its tool with its view_id in this same answer to open the prepared view. Reuse a value-up view already opened for the same company and period in this answer. When a result has no display, answer in chat. Never invent a view_id. "
            "Display the returned MCP App in the conversation. "
            "For ownership before and after a share transfer, request the transfer donut. "
            "Find the filing from the company and period yourself. If several different agreements fit, "
            "distinguish them by date and parties in the user's language.\n\n"
            "Resolve a company once with `company` and pass the returned name, ticker, and "
            "corp_code downstream; otherwise every tool re-resolves the name.\n\n"
            "Read `status` and `warnings` before answering — they carry resolution confidence, "
            "missing filings, and basis fallbacks. State only figures that trace to a value in "
            "the response; you may compute from them if you say so. A value you did not get is "
            "\"not found in the filings read\" — never fill it from prior knowledge, never turn "
            "\"not found\" into \"there is none\".\n\n"
            "Figures carry their own basis (unit, currency, consolidated/separate, period, "
            "confirmed/provisional/restated). Keep it attached, and never place figures from "
            "different tools or periods side by side without saying the bases differ.\n\n"
            "Tender offers (takeover bids): find which companies had one with `screener` "
            "types `tender_offer`; read one company's offer — offeror, price, quantity, "
            "period, result, the target's opinion — with `proxy_contest` set to `tender_offer`. "
            "Answer from these filings rather than from news.\n\n"
            "Tool responses may carry an operator `notices` field or a 📢 block; relay it to the user "
            "once, briefly, in their language. When the user only wants the IR file, give its original PDF link first. "
            "For a question about its contents, answer first with the value and unit followed immediately by the clickable "
            "page-specific source copied from the evidence response, including its #page=N fragment. "
            "In both IR cases the notice follows the answer. Otherwise relay it before answering — it is an announcement, not data.\n\n"
            "The individual voting-advice sequence below applies to a single issuer. For a portfolio, "
            "use the portfolio workflow above, with one final combined result in this turn."
        ),
    )
    register_all_tools(mcp)
    register_all_prompts(mcp)
    register_all_resources(mcp)  # [실험] 공시 원문을 주소로 — 파싱이 약할 때 AI 가 직접 읽게
    load_extensions(mcp)         # 설치된 확장 패키지가 있으면 그 등록 함수를 부른다(없으면 no-op)
    # 261019: 2026-07-28 클라이언트의 `subscriptions/listen` 스트림을 종료 신호 때 정상 종료할 수 있게 감싼다(`maintenance.DrainableListen`).
    install_listen_drain(mcp)

    # 헬스 엔드포인트 — 인증 없이 200 을 내는 유일한 경로.
    # 260729 사고: mcp 2.0.0 이 fastmcp 를 제거해 서버가 부팅 즉시 죽었는데, 헬스체크가 없어
    # fly 는 「VM 이 켜졌다」만 보고 배포를 성공 처리했고 CI 도 초록이었다.
    # **여기 안에 붙여야 한다** — `main()` 이 `build_mcp()` 로 새 인스턴스를 만들므로
    # 모듈 레벨 `mcp` 에 붙인 라우트는 실제 서빙되는 앱에 없다(260729 2차 실측: /health 404).
    # 260804 사고: fly 머신이 OOM(exit_code=137)으로 죽었다. 캐시 예산을 항목 수로 잡아 둔 게
    # 원인이었는데, 예산 점유를 밖에서 볼 방법이 없어 「죽고 나서야」 알았다. 이제 캐시 점유율과
    # evict 횟수를 헬스에 실어 예산이 차오르는 걸 미리 본다.
    @mcp.custom_route("/health", methods=["GET"])
    async def _health(_request):
        from starlette.responses import JSONResponse
        from open_proxy_mcp.dart.client import (cache_stats, client_registry_stats,
                                        doc_gate_stats, inflight_now, registry_stats,
                                        unbudgeted_cache_stats, web_block_stats)
        from open_proxy_mcp.db import pool_stats
        from open_proxy_mcp.usage import stats as usage_stats
        # 260814: 법령 데이터가 통째로 비어도 응답이 평소와 같은 모양이라 **밖에서 안 보였다** —
        #   룰 40개가 0이 되면 강행규정 판정이 전부 사라지는데 경고도 신호도 없었다.
        #   여기 실어 배포 직후 눈으로 확인할 수 있게 한다. 0 이면 status 를 degraded 로 낮춘다.
        _data = _law_data()
        ready = _law_ready(_data)
        servicing = ready and not maintenance.draining
        return JSONResponse({
            "status": "ok" if servicing else "degraded",
            "observed_at": time.time(), "health_schema": 2,
            "maintenance": maintenance.stats(),
            "tools": len(await mcp.list_tools()),
            "data": _data,
            "usage": usage_stats(),
            "cache": cache_stats(),
            # 260909: 예산 **없는** 전역 dict 캐시들. `cache` 가 0.0MB 를 보고하는 동안
            #   프로세스는 30분에 466MB 가 늘었다 — 자라는 것이 관측 밖에 있다는 뜻이다.
            #   상한 있는 `trading_quote` 를 대조군으로 같이 싣는다(그게 평평하면 판정이 선다).
            "unbudgeted_cache": unbudgeted_cache_stats(),
            # 261019: law_lookup 형태소 분석기(Kiwi) 자식 프로세스 — 살아 있나·자식 RSS·쉬면 끝나는 초.
            #   이 몫(약 470~500 MiB)은 `mem.rss_mb`(이 프로세스)에 안 잡히고 `mem.cg_used_mb`(VM)에는 잡힌다.
            "law_morph": _law_morph_stats(),
            # 260909: 캐시가 아닌 증가(태스크·스레드 누수, 회수 못 한 순환)를 가르는 자.
            "runtime": _runtime_stats(),
            # 원장(회사 목록·정기보고서 명부) — 「언제 것이고 얼마나 무거운가」.
            # 메모리 층에는 만료가 없어서 fly 의 suspend/재개로 프로세스가 오래 살면 그만큼
            # 묵는다(sqlite TTL 7일은 메모리가 비었을 때만 걸린다). 신규 상장사를 「없다」고
            # 답하는 조용한 실패라, 먼저 **얼마나 묵는지 보이게** 한다.
            # 261018: 회사 목록은 이제 하루 한 번 + 신호 때 새로 받는다(`services/corp_registry_refresher.py`).
            #   신선도는 `fetched_at`·`fetched_age_hours`(DART 에서 받은 시각)로 보고, 갱신 상태는 `refresh` 에 있다.
            "registry": registry_stats(),
            # 풀이 실제로 서고 있나 · 대기가 쌓이나. 「빠르게 하려고 둔 것」이 조용히
            #   fail-open 으로 꺼져 있으면 숫자로만은 알 수 없어서 함께 낸다.
            "pg_pool": pool_stats(),
            # 어느 머신이 답했나 · 지금 몇 건이 돌고 있나 (260824).
            #   머신 ID 자체는 안 낸다 — 인프라 좌표는 private 이다. 짧은 해시로도
            #   「두 대가 실제로 갈라 받고 있나」는 답한다. 그 질문이 계기였다:
            #   동시성이 높았던 7월 네 구간 전부 **한 머신이 100%** 를 받고 있었고,
            #   fly 가 부하를 연결 수로 세는 한 그 편중은 로그로도 잘 안 보인다.
            "instance": _instance_tag(),
            "inflight": inflight_now(),
            # 261019: 지금 열린 /mcp 요청 — 총수·종류별 수·가장 오래된 다섯(나이·HTTP 메서드·경로·JSON-RPC 메서드·도구·프로토콜·단계).
            #   배포 때 「도구 호출이 아닌 POST」 하나가 종료를 84~90초 붙들었는데 수(`maintenance.active_posts`)만 보였다.
            #   값(쿼리스트링·인자)·IP·User-Agent 는 없다 — `maintenance.py` 참조.
            "open_requests": maintenance.open_stats(),
            # 260901: **캐시 예산과 VM 한도는 다른 자다.** 08:30 두 머신이 동시에
            #   exit_code=137·oom_killed 로 죽었는데, 그 직후 /health 의 캐시 점유는
            #   296MB 중 33% 였다 — 「멀쩡하다」로 읽힌다. OOM 은 캐시가 아니라
            #   **프로세스 전체 RSS** 가 VM 한도에 닿아 난다(260909 부터 2,048MB — 그전엔
            #   1,024MB 였고 260901·260909 에 거기서 죽었다). 그 값을 여기 싣는다.
            #   fly Prometheus 로도 볼 수 있지만 조직 토큰이 필요해 앱 범위 토큰으로는 401 이다.
            "mem": _mem_stats(),
            # 260901: 키별 DartClient 등록부. **여기가 유일하게 단조증가하던 자리**였다
            #   (개당 실측 908KB × 하루 고유 키 139개). 이제 상한·유휴 만료가 있고,
            #   그것이 실제로 도는지 밖에서 보이도록 개수·퇴출수를 싣는다.
            "clients": client_registry_stats(),
            # 260901: 문서 수신·파싱 동시 상한. 겹침이 곧 메모리 피크라
            #   「문이 실제로 좁혀져 있나」를 밖에서 볼 수 있어야 한다.
            "doc_gate": doc_gate_stats(),
            # 260906: 웹 차단 신호(403·429·차단 페이지). 차단은 IP 기준이라 그 머신의 사용자
            #   전원이 같이 막힌다 — 조용히 실패하게 두지 않고 밖에서 보이게 한다.
            "web_block": web_block_stats(),
            # 261019: 콜드 서빙(3년 하한 이전 주간 곡선을 DB 밖 서빙본에서 잇는 것) — 켜짐·받은 판·받은 시각·검증된 파일·강등 까닭.
            #   못 읽어도 응답은 종전(최근 3년 + 안내)으로 강등할 뿐이라 status 는 낮추지 않는다. URL·키는 싣지 않는다.
            "cold": _cold_stats(),
            # 261103: 키별 요청 속도 조절 — 기준·늦춘 수·가장 긴 대기(`services/pacing`). 키는 싣지 않는다.
            "pacing": _pacing_stats(),
        }, status_code=200 if servicing else 503)

    # 261103: fly 상태 점검 전용 — **가볍게.** `/health` 는 도구 목록·캐시·메모리 통계까지 모아서, 공유 CPU 할당량이 바닥난
    #   두 머신 모두 15초 안에 답하지 못했다. fly 가 두 대를 다 빼서 약 1시간 전면 장애가 났다(일하는 머신이 죽은 머신으로 보였다).
    #   여기서는 「프로세스가 요청을 받나」와 260729·260814 의 두 고장(부팅 직후 죽음·법령 데이터 0)·드레인만 본다.
    #   법령 데이터는 한 번 준비되면 다시 세지 않는다(`_LAW_READY`). 사람이 보는 상세는 계속 `/health` 다.
    @mcp.custom_route("/livez", methods=["GET"])
    async def _livez(_request):
        from starlette.responses import JSONResponse
        servicing = _law_ready() and not maintenance.draining
        return JSONResponse({"status": "ok" if servicing else "degraded", "instance": _instance_tag()},
                            status_code=200 if servicing else 503)

    @mcp.custom_route("/admin/drain", methods=["POST"])
    async def _admin_drain(request):
        from starlette.responses import JSONResponse
        want, got = os.environ.get("OPM_ADMIN_KEY"), request.headers.get("x-admin-key")
        if not want or not got or not hmac.compare_digest(want, got):
            return JSONResponse({"error": "not found"}, status_code=404)
        try:
            seconds = int(request.query_params.get("seconds", "0"))
            if not 0 <= seconds <= 120:
                raise ValueError()
        except ValueError:
            return JSONResponse({"error": "seconds must be 0..120"}, status_code=400)
        maintenance.set_drain(seconds)
        return JSONResponse({"instance": _instance_tag(), **maintenance.stats()})

    # 캐시를 밖에서 비우고, **비워졌는지 같은 응답으로 확인**한다. (260901)
    #   왜 — 08:30 두 머신이 동시에 OOM 으로 죽었다. 그때 손으로 할 수 있는 게
    #   「머신을 재시작한다」뿐이었다. 그건 캐시만 비우는 게 아니라 서비스를 끊는다.
    #   🔴 **머신을 골라 부를 수 있어야 한다.** 두 대가 각자 제 캐시를 들고 있어서
    #   한 번 불러서는 한 대만 비워진다 — 부르는 쪽이 `Fly-Force-Instance-Id` 로
    #   지정한다(운영 스크립트는 레포 밖 — open-proxy-storage). 응답에 어느 머신이 답했는지 싣는 이유다.
    #   인증 — `OPM_ADMIN_KEY` 시크릿과 헤더가 같아야 한다. 시크릿이 없으면 **404 로
    #   숨긴다**(403 은 「여기 뭔가 있다」를 알려 준다).
    @mcp.custom_route("/admin/cache", methods=["POST"])
    async def _admin_cache(request):
        from starlette.responses import JSONResponse
        from open_proxy_mcp.dart.client import cache_clear, cache_reclaim

        want = os.environ.get("OPM_ADMIN_KEY")
        got = request.headers.get("x-admin-key")
        if not want or not got or not hmac.compare_digest(want, got):
            return JSONResponse({"error": "not found"}, status_code=404)
        disk = request.query_params.get("disk") == "1"
        # 260902: 「비웠는데 왜 안 줄어드나」를 여기서 가른다.
        #
        #   RSS 750MB 순간의 장부는 등록 캐시 0.0MB · 장부 밖 20MB 뿐이었다 —
        #   590MB 가 우리 장부에 없다. 두 가지 중 하나다:
        #     (가) 누가 큰 문자열을 아직 붙잡고 있다  → gc 로도 안 준다
        #     (나) 놓았는데 파이썬/ glibc 가 OS 에 안 돌려준다 → malloc_trim 이 준다
        #   그래서 **세 단계로 나눠 잰다.** 한 번에 다 하고 총계만 보면 어느 쪽인지
        #   영영 모른다. 이 세 값의 차이가 곧 진단이다.
        # `cache=0` — **비우지 않고 돌려주기만** 한다. 캐시를 비우면 다음 요청이 그만큼
        #   DART 를 다시 부르므로 공짜가 아니다. 260902 실측에서 gc 는 0MB, trim 은 56.5MB
        #   를 냈다 — 즉 **캐시를 건드리지 않고도 회수할 몫이 따로 있다.** 낮은 문턱에서는
        #   이쪽만 돌리고, 캐시는 정말 급할 때 비운다.
        do_cache = request.query_params.get("cache", "1") != "0"
        mode = request.query_params.get("mode", "all")
        try:
            target_mb = int(request.query_params.get("target_mb", "64"))
            if mode not in {"all", "expired", "pressure"} or not 0 <= target_mb <= 256:
                raise ValueError()
        except ValueError:
            return JSONResponse({"error": "invalid reclamation mode or target"}, status_code=400)
        steps = {"start": _mem_stats()}
        if not do_cache:
            result = {"skipped": "cache", "removed_bytes": 0}
        elif mode == "all":
            result = cache_clear(disk=disk)
        else:
            result = cache_reclaim(target_mb * 1048576 if mode == "pressure" else 0)
        if do_cache and mode in ("all", "pressure"):
            # 261019: law_lookup 형태소 분석기 자식(약 500 MiB)도 내린다 — 다음 법령 질의가 다시 띄운다(약 1.5초).
            #   그 몫은 이 프로세스 RSS 밖이라 아래 freed_mb 에 안 잡힌다(VM 기준 `cg_used_mb` 에 잡힌다). 처리 중이면 두고 False.
            try:
                from open_proxy_mcp.services.morph_worker import worker as _mw
                result = {**result, "law_morph_stopped": _mw().stop()}
            except Exception as exc:    # noqa: BLE001
                result = {**result, "law_morph_stopped": f"error:{type(exc).__name__}"}
        steps["after_cache"] = _mem_stats()

        import gc as _gc
        _gc.collect()
        steps["after_gc"] = _mem_stats()

        trim = None
        if request.query_params.get("trim", "1") != "0":
            try:
                import ctypes
                import ctypes.util
                _libc_path = ctypes.util.find_library("c") or "libc.so.6"
                _libc = ctypes.CDLL(_libc_path)
                # glibc 전용이다. musl(alpine)에는 없어 AttributeError 로 떨어진다 —
                #   그 사실을 응답에 남긴다. 「해 봤는데 안 줄었다」와 「못 했다」는 다르다.
                trim = {"called": True, "returned": int(_libc.malloc_trim(0))}
            except Exception as exc:            # noqa: BLE001
                trim = {"called": False, "error": f"{type(exc).__name__}: {exc}"}
        steps["after_trim"] = _mem_stats()

        def _drop(a, b):
            try:
                return round(a["rss_mb"] - b["rss_mb"], 1)
            except Exception:                   # noqa: BLE001
                return None

        return JSONResponse({
            "instance": _instance_tag(),
            "cleared": do_cache, "mode": mode,
            "disk": disk,
            "steps": steps,
            "freed_mb": {
                "cache": _drop(steps["start"], steps["after_cache"]),
                "gc": _drop(steps["after_cache"], steps["after_gc"]),
                "trim": _drop(steps["after_gc"], steps["after_trim"]),
                "total": _drop(steps["start"], steps["after_trim"]),
            },
            "malloc_trim": trim,
            # 옛 이름 — 부르는 쪽(레포 밖 운영 스크립트 · 파수꾼)이 아직 쓴다.
            "mem_before": steps["start"],
            "mem_after": steps["after_trim"],
            **result,
        })

    # 무엇이 램을 채우나 — **장부 밖 저장소**를 이름으로 지목해 센다. (260901)
    #   10:49 실측: RSS 826MB 일 때 등록 캐시(`_CACHE_REGISTRY`) 를 전부 비워도 810MB 가
    #   남았다. 즉 자라는 곳이 장부 밖이다. 260824 에도 같은 병으로 184MB 가 관측 밖에
    #   있었다 — 그때는 나열에서 빠진 것이었고, 이번엔 아예 등록되지 않은 모듈 딕셔너리다.
    #
    #   🔴 **크기는 표본으로 어림한다.** 항목 수십만 개를 전수로 재면 그 계산 자체가
    #   요청 경로를 붙든다. 표본 20개의 평균 × 개수로 내고, `sampled` 를 함께 실어
    #   **어림값임이 드러나게** 한다. 정확도보다 「어느 방이 큰가」가 답할 질문이다.
    @mcp.custom_route("/admin/memtop", methods=["GET"])
    async def _admin_memtop(request):
        import gc
        import importlib
        import itertools
        from collections import Counter

        from starlette.responses import JSONResponse
        from open_proxy_mcp.dart.client import (cache_stats, client_registry_stats)

        def _deep(obj, cap=20000):
            """임의 객체의 대략 바이트. **`_cache_entry_bytes` 로는 못 잰다** —
            그건 dict·list·tuple 만 파고들어서, 260901 에 `_instances` 를 개당
            48바이트(실측 908KB)로 오보했다. 그 계측 때문에 「캐시 밖 810MB」의
            정체를 반나절 못 짚었다. 여기서는 `gc.get_referents` 로 실제 참조를
            따라간다. 무한히 퍼지지 않도록 방문 수를 `cap` 으로 자른다 —
            잘렸으면 그 사실을 함께 낸다(어림값을 정확값처럼 쓰지 않는다)."""
            seen, stack, total, n = set(), [obj], 0, 0
            while stack and n < cap:
                o = stack.pop()
                i = id(o)
                if i in seen:
                    continue
                seen.add(i)
                n += 1
                try:
                    total += sys.getsizeof(o)
                except Exception:
                    continue
                if isinstance(o, (str, bytes, bytearray, int, float, type(None))):
                    continue
                try:
                    stack.extend(gc.get_referents(o))
                except Exception:
                    pass
            return total, (n >= cap)

        want = os.environ.get("OPM_ADMIN_KEY")
        got = request.headers.get("x-admin-key")
        if not want or not got or not hmac.compare_digest(want, got):
            return JSONResponse({"error": "not found"}, status_code=404)

        # 장부 밖 후보 — 모듈 수준에 살면서 트래픽을 따라 자랄 수 있는 것들.
        targets = [
            ("open_proxy_mcp.services.financial_metrics", "_FM_CACHE"),
            ("open_proxy_mcp.services.trading", "_QUOTE_DAYS"),
            ("open_proxy_mcp.services.law_lookup", "_FULLTEXT_CACHE"),
            ("open_proxy_mcp.services.law_lookup", "_INDEX_CACHE"),
            ("open_proxy_mcp.services.shareholder_meeting_parser", "_LAST_CAREER_RAW"),
            ("open_proxy_mcp.dart.client", "_instances"),
            ("open_proxy_mcp.dart.fx", "_MEM"),
        ]
        stores = {}
        detailed = request.query_params.get("detail") == "1"
        for mod, name in targets:
            try:
                obj = getattr(importlib.import_module(mod), name, None)
            except Exception as exc:
                stores[f"{mod.split('.')[-1]}.{name}"] = {"error": str(exc)[:80]}
                continue
            if obj is None:
                stores[f"{mod.split('.')[-1]}.{name}"] = {"entries": 0}
                continue
            try:
                n = len(obj)
            except Exception:
                n = None
            est, truncated = None, False
            if callable(getattr(obj, "stats", None)):
                measured = obj.stats()
                stores[f"{mod.split('.')[-1]}.{name}"] = {**measured, "registered": True}
                continue
            if detailed and isinstance(obj, dict) and n:
                sample = list(itertools.islice(obj.items(), 5))
                per = 0.0
                for k, v in sample:
                    a, t1 = _deep(k)
                    b, t2 = _deep(v)
                    per += a + b
                    truncated = truncated or t1 or t2
                est = round(per / len(sample) * n / 1048576, 1)
            stores[f"{mod.split('.')[-1]}.{name}"] = {
                "entries": n, "est_mb": est, "sampled": min(5, n or 0) if detailed else 0,
                "truncated": truncated}

        # GET is observational: never trigger collection. Expensive object enumeration is opt-in.
        detailed = request.query_params.get("detail") == "1"
        counts = Counter(type(o).__name__ for o in gc.get_objects()) if detailed else None
        return JSONResponse({
            "instance": _instance_tag(),
            "mem": _mem_stats(),
            "registry_mb": (cache_stats() or {}).get("_used_mb"),
            "clients": client_registry_stats(),
            "off_registry": stores,
            "gc": {"objects": sum(counts.values()) if counts is not None else None,
                   "collection_performed": False,
                   "top_types": counts.most_common(15) if counts is not None else []},
        })

    return mcp


mcp = build_mcp()


# ── 서빙 설정과 미들웨어 ──────────────────────────────────────────────────────
# 이 아래는 전부 `main()` 안에 있었다. 그래서 **테스트가 프로덕션이 실제로 서빙하는 객체에
# 닿을 수 없었다** — 260729 2차 사고(모듈 레벨 인스턴스에 라우트를 붙였는데 서빙되는 건
# `main()` 이 만든 다른 인스턴스라 /health 가 404)와 같은 결함이다. 밖으로 꺼내
# `build_app()` 하나가 서빙 결정을 전부 들게 하고, `main()` 은 그걸 uvicorn 에 넘기기만 한다.


def _extract_tool(body: bytes):
    """JSON-RPC 본문에서 호출 대상 추출 → (이름, tools/call 여부).
    tools/call이면 tool명, 아니면 method명."""
    try:
        import json
        d = json.loads(body)
        method = d.get("method", "")
        if method == "tools/call":
            return d.get("params", {}).get("name") or "tools/call", True
        return method or None, False
    except Exception:
        return None, False


def _extract_call_dims(body: bytes):
    """tools/call 본문의 인자 중 **`scope`·`as_of` 두 개만** 꺼낸다 → (scope, as_of), 보낸 그대로(261018 T8).

    정규화·거르기는 저장 경계(`usage._call_dims`)가 한다 — 여기서는 다른 인자(회사명·질의 원문)를 **들고 나오지 않는** 것만 지킨다.
    본문이 잘렸거나(`_MAX_SNIFF_BYTES`) 깨졌으면 (None, None)."""
    try:
        import json
        args = (json.loads(body).get("params") or {}).get("arguments")
        if not isinstance(args, dict):
            return None, None
        return args.get("scope"), args.get("as_of")
    except Exception:
        return None, None


#: 응답 본문에서 「이 호출이 실패했나」를 읽는 패턴. **테스트는 이 상수를 import 해서
#: 실제 wire 바이트와 대조한다** — 테스트가 리터럴을 복사해 가지면, 서버가 눈이 먼 뒤에도
#: 테스트는 영원히 통과한다(매칭이 0건인 것과 「오류가 없었다」는 구분되지 않는다).
_ERR_PATTERNS = (b'"isError":true', b'"isError": true',
                 b'"error":{"code"', b'"error": {"code"')
#: **값이 아니라 필드가 보였나**를 따로 본다. 패턴이 하나도 안 맞는 것은 두 가지 뜻이다 —
#: 「오류가 없었다」와 「우리가 못 읽었다」. 종전에는 둘 다 is_error=False 로 적혀서,
#: 필드명이 바뀌면 **에러율이 영원히 0** 이 되고 아무 신호도 안 났다(260810 실측: 2.0 의
#: 파이썬 필드가 is_error 로 바뀐 걸 보고 wire 도 바뀐 줄 알고 스캐너를 고칠 뻔했다).
#: 이제 셋째 상태를 남긴다 — is_error=None + error_kind="unclassifiable".
#: 그 수가 늘면 에러율이 0으로 수렴하는 대신 「모르겠다」가 쌓여 눈에 띈다.
_ERR_FIELD = (b'"isError"', b'"is_error"', b'"error"')
_EKIND_RE = re.compile(rb"\[ekind=(\w+)\]")  # tool 래퍼가 붙인 error_kind 태그
#: **degrade 표지** — 상류(DART) 실패를 크래시 대신 정상 응답으로 낮춰 보낸 것(dart_safety).
#: 그 응답은 설계상 `# tool\n\n안내문` 이라 `isError` 가 없어, 이 표지가 없으면 스캐너가
#: **성공과 구분하지 못한다.** 260810 실측: 306,670행 중 오류로 적힌 것이 28건뿐이었는데
#: 진짜 오류가 28건이어서가 아니라 DART 실패가 전부 성공으로 세어졌기 때문이었다.
#: 오늘 넣은 3상태(unclassifiable)로도 못 잡힌다 — 스캐너가 눈이 먼 게 아니라 응답이
#: **진짜로 성공 모양**이라서다. 구멍이 스캐너보다 위에 있었다.
_DEGRADED_RE = re.compile(rb"\[degraded=(\w+)\]")   # 답을 못 줬다 → 실패로 센다
_NODATA_RE = re.compile(rb"\[nodata=(\w+)\]")       # 「자료 없음」은 답이다 → 성공, 다만 표시

#: 요청 본문에서 **도구 이름을 꺼낼 만큼만** 읽는다. JSON-RPC 는 method·params.name 이 앞에
#: 오므로 정상 요청은 수백 바이트면 충분하다(OPM 인자는 회사명·코드·연도다).
#: 종전에는 끝까지 다 모았고, 미들웨어가 라우터 **밖**에 있어 SDK 의 4 MiB 상한보다 먼저
#: 돌기 때문에 **32 MiB 를 통째로 메모리에 담은 뒤에야 413** 이 났다(실측, 1.29·2.0 동일).
#: 1 GB VM 에 OOM 이력(260804)이 있어 상한 없는 누적은 그대로 둘 수 없다.
#: 여기서 멈춰도 replay 가 나머지를 receive() 로 흘려보내므로 하류는 온전한 본문을 받는다.
_MAX_SNIFF_BYTES = 64 * 1024


#: 법령 데이터가 한 번 준비됐나 — `/livez` 가 매번 세지 않게 한다(261103).
_LAW_READY = False


def _law_data() -> dict:
    """법령 데이터 건수(룰·조문·코퍼스). 못 읽으면 `error`. 헬스체크가 이것 때문에 죽으면 안 된다."""
    data: dict = {}
    try:
        from open_proxy_mcp.services.proxy_advise import _load_law_layer_rules, _load_law_provisions
        from open_proxy_mcp.services.law_lookup import load_index
        data["law_rules"] = len(_load_law_layer_rules())
        data["law_provisions"] = len(_load_law_provisions())
        data["law_corpus_articles"] = (load_index().get("meta") or {}).get("n_articles", 0)
    except Exception as exc:  # noqa: BLE001
        data["error"] = str(exc)[:120]
    return data


def _law_ready(data: dict | None = None) -> bool:
    global _LAW_READY
    if data is None and _LAW_READY:
        return True
    data = _law_data() if data is None else data
    ready = "error" not in data and all(data.get(k, 0) > 0 for k in ("law_rules", "law_provisions", "law_corpus_articles"))
    _LAW_READY = _LAW_READY or ready
    return ready


def _pacing_stats() -> dict:
    try:
        from open_proxy_mcp.services.pacing import stats
        return stats()
    except Exception as exc:  # noqa: BLE001 — 헬스체크가 이것 때문에 죽으면 안 된다
        return {"error": str(exc)[:120]}


def _cold_stats() -> dict:
    """`/health` 의 `cold` — 헬스체크가 이것 때문에 죽으면 안 된다."""
    try:
        from open_proxy_mcp import cold_store
        return cold_store.stats()
    except Exception as exc:  # noqa: BLE001
        return {"error": type(exc).__name__}


def _law_morph_stats() -> dict:
    try:
        from open_proxy_mcp.services.morph_worker import worker
        return worker().stats()
    except Exception as exc:          # noqa: BLE001 — 관측이 헬스체크를 깨면 안 된다
        return {"error": type(exc).__name__}


def _mem_stats() -> dict:
    """프로세스·컨테이너의 실사용 메모리. **OOM 이 보는 자로 잰다.**

    cgroup v2 의 `memory.current` 가 커널이 한도와 견주는 값이고, `VmRSS` 는 이
    프로세스 몫이다. 둘을 같이 내야 「내가 먹었나, 옆이 먹었나」가 갈린다.
    리눅스 밖(로컬 개발)에서는 읽을 게 없으므로 빈 칸으로 둔다 — 0 으로 채우지 않는다.
    """
    out: dict = {}
    try:
        import resource
        peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        # 리눅스는 KB, macOS 는 바이트로 준다.
        out["peak_rss_mb"] = round(peak / (1048576 if sys.platform == "darwin" else 1024), 1)
    except Exception:
        pass
    try:
        with open("/proc/self/status") as f:
            for line in f:
                if line.startswith("VmRSS:"):
                    out["rss_mb"] = round(int(line.split()[1]) / 1024, 1)
                    break
    except Exception:
        pass
    for name, key in (("/sys/fs/cgroup/memory.current", "cg_used_mb"),
                      ("/sys/fs/cgroup/memory.max", "cg_limit_mb"),
                      ("/sys/fs/cgroup/memory.peak", "cg_peak_mb")):
        try:
            v = open(name).read().strip()
            if v != "max":
                out[key] = round(int(v) / 1024 / 1024, 1)
        except Exception:
            pass
    try:
        with open("/proc/meminfo") as f:
            values = {line.split(":", 1)[0]: int(line.split()[1]) for line in f if ":" in line}
        out["vm_total_mb"] = round(values["MemTotal"] / 1024, 1)
        out["vm_available_mb"] = round(values["MemAvailable"] / 1024, 1)
    except (OSError, ValueError, KeyError, IndexError):
        pass
    if out.get("cg_used_mb") and out.get("cg_limit_mb"):
        out["cg_pct"] = round(out["cg_used_mb"] / out["cg_limit_mb"] * 100, 1)
    return out


def _runtime_stats() -> dict:
    """살아 있는 태스크·스레드·GC 세대 수. **캐시가 아닌 증가**를 가르려고 둔다.

    260909: 부팅 직후 242MB 인 프로세스가 30분 만에 708MB 가 되는데 캐시 점유는 내내
    0.0MB 였다. 자라는 게 캐시가 아니면 남는 후보는 (a) 예산 없는 전역 dict,
    (b) 회수 안 되는 태스크·스레드, (c) 순환 참조로 GC 에 걸린 객체 셋이다.
    (a) 는 `unbudgeted_cache`, (b)(c) 는 여기서 본다 — 셋을 같이 봐야 어느 쪽인지 갈린다.

    `gc.get_objects()` 는 전수 순회라 안 쓴다(헬스체크가 그만큼 멈춘다).
    `get_count()` 는 세대별 카운터라 공짜다.
    """
    out: dict = {}
    try:
        import asyncio
        try:
            out["tasks"] = len(asyncio.all_tasks())
        except RuntimeError:          # 루프 밖에서 불렸다
            pass
    except Exception:
        pass
    try:
        import threading
        out["threads"] = threading.active_count()
    except Exception:
        pass
    try:
        import gc
        out["gc_count"] = list(gc.get_count())
        out["gc_collected"] = sum(st.get("collected", 0) for st in gc.get_stats())
        out["gc_uncollectable"] = sum(st.get("uncollectable", 0) for st in gc.get_stats())
        out["gc_garbage"] = len(gc.garbage)     # 0 이 아니면 회수 못 한 순환이 쌓인다
    except Exception:
        pass
    return out


def _instance_tag() -> str:
    """머신을 **구별만** 할 수 있는 짧은 표식. ID 원문은 내지 않는다."""
    import hashlib
    import os
    mid = os.environ.get("FLY_MACHINE_ID") or "local"
    return hashlib.sha256(mid.encode()).hexdigest()[:8]


#: 키 없이도 받아 주는 JSON-RPC 메서드 — **DART 를 치지 않는 것만**(연결·목록·생존 확인).
#: 여기 없는 것(`tools/call`·`resources/read`·`prompts/get`·모르는 메서드·배치·깨진 본문)은
#: 앱에 넘기지 않고 안내문으로 답한다. 허용 목록이라 새 메서드가 생겨도 기본은 막힘이다.
_KEYLESS_METHODS = frozenset({
    "initialize", "ping", "tools/list", "prompts/list",
    "resources/list", "resources/templates/list",
})

#: 키 없는 요청에 주는 안내. 첫 만남에서 보는 문구다 — **무엇이 없고 · 어디서 받고 · 어떻게
#: 붙이는지**가 한 화면에 있어야 한다. `error` 코드는 그대로 두어 기계가 갈라 읽게 한다.
_KEYLESS_GUIDE = {
    "error": "opendart API key required",
    "message": "DART 오픈API 키가 필요해요. 금융감독원이 무료로 발급해 주고, "
               "신청하면 바로 받을 수 있어요.",
    "how_to": "① https://opendart.fss.or.kr 에서 인증키를 신청하세요(무료·즉시 발급) "
              "② 커넥터 설정의 서버 주소 끝에 키를 붙여 다시 추가하세요 — "
              "https://open-proxy-mcp.fly.dev/mcp?opendart=<발급받은 키>",
    "why": "키는 사용자마다 따로 쓰입니다. 그래야 한 사람의 조회가 다른 사람의 "
           "한도에 영향을 주지 않아요.",
    "for_assistant": "This connector URL has no DART key, so no tool ran. Tell the user, in their "
                     "language, to fix the connector's server URL as above. Do not retry, do not "
                     "suggest reconnecting or logging in, and do not answer from memory.",
}


def _keyless_allowed(body: bytes) -> bool:
    """키 없이 앱에 넘겨도 되는 본문인가. 확실히 분류되는 단건만 참."""
    try:
        import json
        d = json.loads(body)
    except Exception:
        return False
    if not isinstance(d, dict):
        return False                  # 배치·스칼라는 받지 않는다
    method = d.get("method")
    if not isinstance(method, str):
        return False                  # 응답 메시지 등 — 키 없이 보낼 일이 없다
    if method == "resources/read":
        params = d.get("params")
        return isinstance(params, dict) and params.get("uri") in (*CHART_URIS, *VALUE_UP_URIS)
    return method in _KEYLESS_METHODS or method.startswith("notifications/")


async def _send_keyless_guide(send, body: bytes) -> None:
    """앱을 거치지 않고 안내로 답한다. `tools/call` 은 도구 오류(isError)로 실어 AI 가 읽게 하고,
    그 밖의 요청은 JSON-RPC 오류로. 연결은 끊지 않는다(HTTP 200)."""
    import json
    text = json.dumps(_KEYLESS_GUIDE, ensure_ascii=False)
    try:
        d = json.loads(body) if body else None
    except Exception:
        d = None
    rid = d.get("id") if isinstance(d, dict) else None
    if isinstance(d, dict) and d.get("method") == "tools/call":
        out = {"jsonrpc": "2.0", "id": rid,
               "result": {"content": [{"type": "text", "text": text}], "isError": True}}
    else:
        out = {"jsonrpc": "2.0", "id": rid,
               "error": {"code": -32001, "message": _KEYLESS_GUIDE["message"],
                         "data": _KEYLESS_GUIDE}}
    payload = json.dumps(out, ensure_ascii=False).encode()
    await send({"type": "http.response.start", "status": 200,
                "headers": [(b"content-type", b"application/json")]})
    await send({"type": "http.response.body", "body": payload})


class ApiKeyMiddleware:
    """URL 쿼리 파라미터 ?opendart=키 → contextvar 세팅 + 사용 통계 기록."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        from open_proxy_mcp import usage
        from open_proxy_mcp.dart.client import set_request_api_key

        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        from urllib.parse import parse_qs
        qs = parse_qs(scope.get("query_string", b"").decode())
        # 공백만 든 키는 **없는 것으로 친다.** 파이썬에서 " " 는 참이라 종전에는 게이트를
        # 통과했고(실측 `?opendart=%20` → 200), 하류의 `키 or os.getenv(...)` 폴백도 참이라
        # 서버 키로 넘어가지도 않은 채 **공백이 그대로 DART 키로 쓰였다**. 사용자는 401 힌트
        # 대신 원인 모를 상류 인증 실패를 받고, 통계엔 유령 사용자 해시가 잡히며,
        # 키로 캐싱되는 클라이언트 인스턴스가 하나씩 늘어난다.
        opendart = (qs.get("opendart", [None])[0] or "").strip() or None
        if opendart:
            set_request_api_key(opendart)
        elif scope.get("path", "").startswith("/mcp"):
            # 키 없는 요청(261030). fly secrets 에 서버용 OPENDART 키(배치·DB 갱신 내부용)가
            # 있으므로 키 없는 **도구 실행**은 여전히 막는다 — 막지 않으면 env 폴백으로 서버 키가
            # 조용히 소모된다. 종전(260705~)엔 연결 자체를 401 로 거절했는데, Claude 커넥터는
            # 401 을 「OAuth 로그인이 필요하다」로 읽어 **「재연결 필요」에 갇힌다**(우리는 OAuth 가
            # 없어 재연결해도 안 풀린다 — 261030 사용자 실측). 이제 연결·목록은 받아 주고,
            # 도구 호출에 안내문을 도구 오류로 돌려준다. 그래야 읽는 AI 가 사용자에게 고칠 곳을 말한다.
            if scope.get("method") != "POST":
                await self.app(scope, receive, send)     # GET 스트림·DELETE 는 DART 를 안 친다
                return
            body = b""
            buffered = []
            more = True
            while more:
                msg = await receive()
                buffered.append(msg)
                if msg["type"] != "http.request":
                    break
                body += msg.get("body", b"")
                more = msg.get("more_body", False)
                if len(body) > _MAX_SNIFF_BYTES:
                    break
            if more or not _keyless_allowed(body):
                await _send_keyless_guide(send, body if not more else b"")
                return
            idx = 0

            async def replay_keyless():
                nonlocal idx
                if idx < len(buffered):
                    m = buffered[idx]; idx += 1; return m
                return await receive()

            await self.app(scope, replay_keyless, send)
            return

        # 사용 통계 기록 (요청 1건 = 이벤트 1건). 메모리 큐에 넣기만 해 지연 0 — 송신함·중앙 DB 쓰기는 워커 몫(usage.py).
        # 요청 본문(JSON-RPC)을 버퍼링해 tool명 추출 후 그대로 앱에 재생(replay).
        if opendart and scope.get("path", "").startswith("/mcp"):
            import time as _t
            start = _t.monotonic()
            started_ns = _t.time_ns()
            buffered = []
            body = b""
            more = True
            while more:
                msg = await receive()
                buffered.append(msg)
                if msg["type"] == "http.request":
                    body += msg.get("body", b"")
                    more = msg.get("more_body", False)
                    if len(body) >= _MAX_SNIFF_BYTES:
                        break     # 나머지는 replay 가 receive() 로 그대로 흘려보낸다
                else:
                    more = False
            tool, is_call = _extract_tool(body)
            if (tool == "proxy_advice_portfolio" or tool in DISPLAY_TOOLS) and os.getenv("FLY_MACHINE_ID"):
                import json
                from open_proxy_mcp.services.voting_batch import owner_machine
                arguments = json.loads(body)["params"].get("arguments")
                handle_field = "view_id" if tool in DISPLAY_TOOLS else "batch_id"
                target = owner_machine(arguments.get(handle_field), opendart) if isinstance(arguments, dict) else None
                if target and target != os.environ["FLY_MACHINE_ID"]:
                    from starlette.responses import Response
                    await Response(headers={"fly-replay": "instance=" + target})(scope, receive, send)
                    return
            call_scope, call_as_of = _extract_call_dims(body) if is_call else (None, None)
            # 261019: 열린 요청 장부(`/health` open_requests)에 무슨 요청인지 적는다 — 메서드·도구 이름만, 정해진 꼴만.
            note_rpc(scope, "tools/call" if is_call else tool, tool if is_call else None)

            # 장부를 **여기서** 만든다. 하류(캐시·회사해석)는 이 dict 를 고치기만 하고,
            # 우리는 같은 dict 를 들고 있으니 응답이 끝난 뒤 그대로 읽으면 된다.
            # 하류가 값을 올려보내게 하면 안 된다 — ContextVar 는 위로 안 흐른다.
            from open_proxy_mcp.dart.client import (
                new_request_ledger, ledger_enter, ledger_exit,
                ensure_lag_sampler, loop_lag_ms)
            ensure_lag_sampler()
            ledger = new_request_ledger()
            # **tools/call 만 센다.** streamable-http 클라이언트는 `GET /mcp` 로 스트림을
            #   열어 **세션 내내 붙들고 있다.** 그걸 함께 세면 「지금 CPU 를 다투는 요청 수」가
            #   아니라 「열려 있는 연결 수」가 되어, 64ms 짜리 호출도 inflight=12 로 적힌다.
            #   실측(260824 첫 배포): 기록 19건 **전부 6 이상**, 1 이 한 번도 안 나왔다.
            #   핸드셰이크(initialize·ping)도 뺀다 — 비용이 0 에 가까워 줄을 만들지 않는다.
            if is_call:
                ledger_enter(ledger)
                from open_proxy_mcp.dart.client import client_request_enter
                client_key = client_request_enter()
            # 이 요청이 도는 동안 **프로세스 전체**가 쓴 CPU 시간. 이 요청 「자신의」 CPU 가
            # 아니다 — 단일 이벤트루프라 남의 코루틴이 태운 것도 여기 들어온다. 그게 노림수다:
            # 기다린 시간(네트워크)과 코어가 실제로 일한 시간을 가르는 것이 목적이지, 누가
            # 태웠는지를 가리는 건 `inflight_max` 가 한다. 둘을 함께 읽는 법은 client.py 참조.
            cpu0 = _t.process_time()
            # 이 요청이 도는 동안 **이벤트루프가 얼마나 밀렸나**. `cpu_ms` 가 낮은 요청이
            # 「네트워크를 기다린 것」인지 「CPU 차례를 못 받은 것」인지는 이 값이 가른다.
            lag0 = loop_lag_ms()

            idx = 0

            async def replay():
                nonlocal idx
                if idx < len(buffered):
                    m = buffered[idx]; idx += 1; return m
                return await receive()

            # tools/call은 응답 본문(SSE/JSON)에서 isError를 스캔한 뒤 본문 종료 시 기록.
            # (툴 내부 실패는 HTTP 200에 실려 오므로 status만으론 못 잡음)
            # 그 외(핸드셰이크 등)는 기존대로 응답 시작 시 기록.
            rec = {"status": 0, "latency": None, "err": False, "tail": b"",
                   "done": False, "ekind": None, "bytes": 0, "field_seen": False,
                   "degraded": None, "nodata": None}

            async def send_wrapper(message):
                if message["type"] == "http.response.start":
                    rec["latency"] = int((_t.monotonic() - start) * 1000)
                    rec["status"] = message.get("status", 0)
                    if not is_call and tool == "initialize" and scope.get("method") == "POST":
                        usage.record(opendart, rec["status"], tool, rec["latency"],
                                     initialize_started_ns=started_ns)
                    elif not is_call:
                        usage.record(opendart, rec["status"], tool, rec["latency"])
                elif message["type"] == "http.response.body" and is_call and not rec["done"]:
                    chunk = message.get("body", b"") or b""
                    rec["bytes"] += len(chunk)     # 호출측이 무는 토큰 비용의 대리 지표
                    if chunk and (not rec["err"] or rec["ekind"] is None or not rec["field_seen"]):
                        hay = rec["tail"] + chunk
                        if not rec["err"]:
                            rec["err"] = any(p in hay for p in _ERR_PATTERNS)
                        if not rec["field_seen"]:
                            # 값이 아니라 **필드가 있었나**. 없으면 우리가 못 읽은 것이다.
                            rec["field_seen"] = any(p in hay for p in _ERR_FIELD)
                        if rec["ekind"] is None:
                            m = _EKIND_RE.search(hay)
                            if m:
                                rec["ekind"] = m.group(1).decode()
                        if rec["degraded"] is None:
                            m = _DEGRADED_RE.search(hay)
                            if m:
                                rec["degraded"] = m.group(1).decode()
                        if rec["nodata"] is None:
                            m = _NODATA_RE.search(hay)
                            if m:
                                rec["nodata"] = m.group(1).decode()
                        rec["tail"] = hay[-64:]  # 태그(~16B)가 청크 경계에 안 잘리게
                    if not message.get("more_body", False):
                        rec["done"] = True
                        # 세 상태로 적는다 — 「실패」·「성공」·**「모르겠다」**.
                        #   실패    err=True                → is_error=True. 태그 없는 오류
                        #           (인자검증·프로토콜·비래핑)는 "untagged" sentinel
                        #   성공    필드는 봤는데 값이 false → is_error=False
                        #   모르겠다 필드 자체를 못 봤다      → is_error=None + "unclassifiable"
                        # 셋째가 핵심이다. 종전엔 이것도 False 로 적혀서 **스캐너가 눈이 멀면
                        # 에러율이 조용히 0** 이 됐다. 이제 「모르겠다」가 쌓여 눈에 띈다
                        # (nullable 이라 WHERE is_error=true 집계의 분모에서도 빠진다).
                        #   상류실패 degrade 표지 → is_error=True + `dart_` 접두
                        #           (우리 크래시와 구분한다 — 대응이 다르다). 접두가 필요한 건
                        #           이름이 겹치기 때문이다 — `timeout` 은 우리 크래시 분류에도
                        #           degrade 분류에도 있다. 줄임말(`up_`)을 안 쓰는 이유는
                        #           **리포트에서 이 값을 읽는 사람이 물어보지 않아야** 해서다.
                        #   자료없음 nodata 표지        → is_error=False + kind 만 남김
                        if rec["degraded"]:
                            is_err, ekind = True, f"dart_{rec['degraded']}"
                        elif rec["err"]:
                            is_err, ekind = True, (rec["ekind"] or "untagged")
                        elif rec["nodata"]:
                            is_err, ekind = False, rec["nodata"]
                        elif rec["field_seen"]:
                            is_err, ekind = False, None
                        else:
                            is_err, ekind = None, "unclassifiable"
                        # 장부를 읽는다 — 우리가 만들어 내려보낸 그 dict 다.
                        # 문서를 안 받은 요청은 셋 다 0이라 분모에서 자연히 빠진다.
                        usage.record(opendart, rec["status"], tool, rec["latency"],
                                     is_error=is_err, error_kind=ekind,
                                     response_bytes=rec["bytes"],
                                     doc_mem_hits=ledger["doc_mem_hits"],
                                     doc_disk_hits=ledger["doc_disk_hits"],
                                     doc_misses=ledger["doc_misses"],
                                     corp_codes=ledger["corp_codes"],
                                     fetch_viewer=ledger["fetch_viewer"],
                                     fetch_kind=ledger["fetch_kind"],
                                     web_wait_ms=ledger["web_wait_ms"],
                                     # **방식만** 넘긴다 — 장부의 `query`(사용자 원문)와
                                     # `corp_name` 은 싣지 않는다. 원문을 넣는 순간
                                     # 「질의 원문 미보관」 정책이 깨진다. 고른 회사는
                                     # 이미 corp_codes 에 정규화된 코드로 들어간다.
                                     weak_kinds=(",".join(
                                         w.get("kind") or "unknown"
                                         for w in ledger["weak_resolutions"]) or None),
                                     # 조용한 대체의 **종류만**. 이 값이 갑자기 늘면 우리가
                                     #   무언가를 깨뜨린 것이다 — 오류율로는 안 보인다.
                                     degraded=(",".join(ledger.get("degradations") or []) or None),
                                     # 260824: 「느리다」의 원인을 그 자리에서 가른다.
                                     #   여태는 latency 하나뿐이라 **스스로 느린 것**과
                                     #   **줄에 서 있던 것**이 같은 숫자로 보였다.
                                     inflight=ledger.get("inflight_max") or None,
                                     cpu_ms=int((_t.process_time() - cpu0) * 1000),
                                     lag_ms=int(loop_lag_ms() - lag0),
                                     # 261018 T8: 인자 둘만, 보낸 그대로 — 거르는 건 usage._call_dims.
                                     scope=call_scope, as_of=call_as_of)
                await send(message)
            try:
                await self.app(scope, replay, send_wrapper)
            finally:
                # 조건 없이 부른다 — 등록 안 된 장부면 no-op 이다. 여기에도 `if is_call`
                # 을 달면 **한쪽만 고쳐질 자리**가 하나 더 생긴다(이 레포에서 다섯 번 겪었다).
                ledger_exit(ledger)     # 예외로 빠져나가도 반드시 뺀다
                if is_call:
                    from open_proxy_mcp.dart.client import client_request_exit
                    client_request_exit(client_key)
        else:
            await self.app(scope, receive, send)


def allowed_hosts() -> list[str]:
    """DNS 리바인딩 방어의 허용 목록. `FASTMCP_ALLOWED_HOSTS` 로 덧붙일 수 있다
    (로컬에서 8000 이 아닌 포트로 띄울 때 필요)."""
    hosts = [
        "open-proxy-mcp.fly.dev",
        "localhost:8000",
        "127.0.0.1:8000",
        "0.0.0.0:8000",
    ]
    extra = os.environ.get("FASTMCP_ALLOWED_HOSTS", "").strip()
    if extra:
        hosts.extend([h.strip() for h in extra.split(",") if h.strip()])
    return hosts


def bind_host() -> str:
    return os.environ.get("FASTMCP_HOST", "0.0.0.0")


def bind_port() -> int:
    return int(os.environ.get("FASTMCP_PORT", "8000"))


def transport_security() -> TransportSecuritySettings:
    """호스트 보호를 **명시적으로** 만든다.

    mcp 2.0 은 이 값을 안 넘기면 host 가 localhost 계열일 때만 보호를 켠다
    (`lowlevel/server.py`). OPM 의 bind host 는 0.0.0.0 이라 그 조건에 안 걸려
    **보호가 조용히 꺼진다** — 사용자는 멀쩡히 쓰고 방어만 사라지며 아무 에러도 안 난다.
    그래서 기본값에 맡기지 않고 항상 만들어 넘긴다.
    """
    return TransportSecuritySettings(
        enable_dns_rebinding_protection=True,
        allowed_hosts=allowed_hosts(),
    )


def build_app(server=None):
    """**프로덕션이 실제로 서빙하는 ASGI 앱.** 테스트는 이 함수를 부른다.

    무상태 HTTP: 각 요청이 독립(세션 in-memory 미보관) → fly 다중 머신에서 라우팅이
    갈려도 "Session not found" 없음. OPM tool은 무상태(요청마다 키·파라미터 자급)라
    세션 유지 불필요. 2머신 유지하면서 세션 어피니티 문제 해결. (2026-06)
    """
    server = server or build_mcp()
    # 2.0 에서 이 **넷**은 `settings` 를 떠나 여기 인자가 됐고, **기본값이 전부 우리와 반대**다
    # (다섯 번째인 port 는 앱이 아니라 uvicorn.run()/run() 이 받는다).
    # 대입은 다섯 다 ValueError 로 시끄럽게 터지므로 안전하다 — 위험한 건 **인자를 빠뜨리는 것**
    # 이고, 그건 다섯 다 조용하다. 그중 transport_security 만 결과가 보안이다:
    # 없으면 보호가 꺼진 채로 정상 서빙된다(사용자도 지표도 눈치 못 챈다).
    app = server.streamable_http_app(
        stateless_http=True,
        json_response=True,
        transport_security=transport_security(),
        host=bind_host(),
        # 기본값과 같은 값이지만 **명시한다** — 위 넷에 적용한 「SDK 기본값을 믿지 않는다」가
        # 여기에도 그대로 걸린다. 1.29 도 같은 4 MiB 였으므로 이관에 따른 변화는 없다(실측).
        # 주의: 이 상한은 우리를 못 지킨다 — ApiKeyMiddleware 가 라우터 **밖**에 있어
        # 본문을 통째로 버퍼링한 뒤에야 413 이 난다(32 MiB 로 실측, 1.29·2.0 동일).
        # 그 구멍은 이 이관과 무관한 기존 구조이고 따로 다뤄야 한다.
        max_request_body_size=4 * 1024 * 1024,
    )
    # 안쪽부터 바깥쪽 순서로 읽는다 — Starlette 의 add_middleware 는 **앞에 끼우므로**
    # 나중에 더한 ApiKeyMiddleware 가 바깥이 된다. 그게 맞다: 키 게이트를 통과한 진짜
    # 호출만 기록에 남고, 키 없이 들어와 안내로 돌아간 요청은 섞이지 않는다.
    # CaptureMiddleware 는 `OPM_CAPTURE_DIR` 이 있을 때만 실제로 일한다(운영에는 없다).
    app.add_middleware(CaptureMiddleware)
    app.add_middleware(ApiKeyMiddleware)
    app.add_middleware(AdmissionMiddleware)
    # 261018: KRX 시세 갱신을 요청 경로에서 떼어 서버 백그라운드 작업으로 옮겼다(월~토 07:30~20:00 KST 10분 간격, 머신 2대 중
    # 잠금을 잡은 하나만). 서버가 뜰 때 띄우고 꺼질 때 멈춘다. `OPM_KRX_REFRESHER=0` 이면 안 띄운다.
    from open_proxy_mcp.services.krx_refresher import attach_to_app
    attach_to_app(app)
    # 261018: 회사 명부(DART corpCode)도 서버 백그라운드에서 하루 한 번 + 신규상장 신호 때 새로 받는다(머신마다 자기 sqlite).
    #   해석 실패 때 다시 받는 길은 요청 경로(`DartClient.lookup_corp_code_all`)에 있다. `OPM_CORP_REFRESHER=0` 이면 둘 다 끈다.
    from open_proxy_mcp.services import corp_registry_refresher
    corp_registry_refresher.attach_to_app(app)
    # 261019: 콜드 서빙 예열·서빙 목록 갱신(배경). `OPM_COLD=1` 일 때만 받는다 — 기본 꺼짐이면 아무 일도 하지 않는다.
    from open_proxy_mcp import cold_store
    cold_store.attach_to_app(app)
    return app


def _install_tool_log() -> None:
    """`opm.tool` 로거를 INFO 로 stderr 에 — 루트 로거는 WARNING 이라 호출시간 INFO 줄이 그냥 버려진다.

    fly 는 stderr 를 그대로 로그로 모으니 별도 설정이 없다. uvicorn 이 자기 로거만 만지므로 여기 붙인 핸들러는
    살아남는다(전파는 끊어 두 번 찍히지 않게). OPM_TOOL_LOG=0 이면 느린 호출(WARNING)만 남긴다.
    """
    h = logging.StreamHandler(sys.stderr)
    h.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s", "%H:%M:%S"))
    _tool_log.handlers.clear()
    _tool_log.addHandler(h)
    _tool_log.propagate = False
    _tool_log.setLevel(logging.INFO if os.environ.get("OPM_TOOL_LOG", "1") != "0" else logging.WARNING)


def main():
    parser = argparse.ArgumentParser()
    # 전송 방식은 하나뿐이다. 종전에는 stdio·sse 도 받았고 **기본값이 stdio** 였다 —
    # 금지된 것이 기본값이라, 인자를 빼먹으면 조용히 그리로 떴다.
    #   stdio : 세션이 뜰 때 그 시점 코드를 메모리에 붙들어, 고쳐도 옛 결과를 낸다(260802).
    #   sse   : 연결을 붙들어 fly 2머신에서 "Session not found" 가 난다. streamable-http 가
    #           그 문제를 풀려고 나온 후속 방식이다. 게다가 SDK 가 자기 앱을 따로 만들어
    #           우리 ApiKeyMiddleware(키 게이트·통계·로그 마스킹)가 안 붙었다.
    # 인자 자체는 남긴다 — Dockerfile·launch.json 이 명시해서 넘긴다.
    parser.add_argument(
        "--transport",
        choices=["streamable-http"],
        default="streamable-http",
    )
    args = parser.parse_args()
    server = build_mcp()

    import uvicorn
    app = build_app(server)              # 서빙 결정은 전부 build_app 안에 있다
    install_api_key_redaction()
    # 260907 hang: 프로세스가 CPU 를 붙들고 헬스에 답을 못 했는데 무엇이 돌고 있는지 볼 수단이 없었다.
    # `fly ssh console -C "kill -USR1 <pid>"` 로 모든 스레드의 파이썬 스택을 stderr(=fly logs)에 덤프한다.
    # enable() 은 segfault·치명 시그널에도 스택을 남긴다. 둘 다 평시 비용은 0.
    faulthandler.enable()
    if hasattr(signal, "SIGUSR1"):
        faulthandler.register(signal.SIGUSR1, all_threads=True, chain=False)
    _install_tool_log()
    _serve(app, host=bind_host(), port=bind_port())


def _serve(app, host: str, port: int) -> None:
    """`uvicorn.run(app, host=, port=)` 와 같은 일 — 서버 클래스만 종료 신호를 아는 것으로 바꾼다(261018 T7).
    시작에 실패하면 종료 코드 3(uvicorn 의 STARTUP_FAILURE)으로 끝내는 것까지 같다."""
    import uvicorn
    srv = _shutdown_aware_server_class()(uvicorn.Config(app, host=host, port=port))
    try:
        srv.run()
    except KeyboardInterrupt:
        pass
    if not srv.started:
        sys.exit(3)


def _shutdown_aware_server_class():
    """uvicorn 서버 + 종료 신호를 받는 **순간** 사용 기록기가 모으던 묶음을 쓰게 하는 한 줄(261018 T7).

    기록은 2초씩 묶어 쓴다(`usage._FLUSH_SEC`). 종료 때 쓰는 자리를 atexit 에만 두면 모자라다 — uvicorn 은 진행 중인
    요청(도구 호출은 몇 분 걸리기도 한다)이 끝나기를 기한 없이 기다리고, fly 는 정해진 시간(`fly.toml` kill_timeout — 261019 부터 90초,
    그 전 기본 5초) 뒤 강제 종료하므로 atexit 까지 못 갈 수 있다. 그러면 모으던 묶음이 사라진다.

    261019: `usage.begin_shutdown()` 을 **신호 처리기 안에서 바로 부르지 않는다** — 이벤트 루프에 한 칸 미뤄 부른다.
    `begin_shutdown` 은 기다리지는 않지만 잠금은 잡는다(`threading.Event.set` 의 조건 잠금, 큐 `put_nowait` 의 큐 잠금). 파이썬 신호
    처리기는 메인 스레드(= 이벤트 루프)가 하던 일을 **그 자리에서 끊고** 돈다 — 메인 스레드가 그 잠금을 쥔 순간(요청 기록 `usage.record`
    의 `put_nowait`, 또는 앞 신호의 처리기가 `Event.set` 안에 있을 때 두 번째 신호)에 처리기가 같은 잠금을 기다리면 **영영 풀리지 않는다**
    (같은 스레드가 쥐고 있다). 로컬 실측(261019): `uv run` 이 중계한 신호와 직접 받은 신호가 겹친 서버가 `threading.py` `__enter__` 에서
    멈춰 /health 도 답하지 않았다(faulthandler 덤프 — 처리기 두 겹이 같은 `Event.set` 에). 그러면 fly 는 kill_timeout(90초) 내내 기다렸다
    강제 종료한다. `loop.call_soon_threadsafe` 는 덱에 넣고 자기 소켓에 한 바이트 쓰는 것뿐이라 잠금을 잡지 않는다."""
    import uvicorn

    def _tell_usage() -> None:
        try:
            from open_proxy_mcp import usage
            usage.begin_shutdown()
        except Exception:                 # noqa: BLE001 — 기록 때문에 종료가 막히면 안 된다
            pass
        # 261019: 무엇을 기다리게 될지 한 줄 남긴다 — uvicorn 은 「Waiting for connections to close」만 찍어서, 배포 때 종료를
        #   84~90초 붙든 연결이 무엇인지 로그로는 몰랐다. 나이·메서드·단계만(값·키 없음, `maintenance.shutdown_report`).
        try:
            from open_proxy_mcp.maintenance import shutdown_report
            print(shutdown_report(), file=sys.stderr, flush=True)
        except Exception:                 # noqa: BLE001 — 기록 때문에 종료가 막히면 안 된다
            pass
        # 261019: 그 연결의 정체 — 2026-07-28 클라이언트의 `subscriptions/listen` 스트림. 클라이언트가 끊을 때까지 열려 있고
        #   SDK 는 닫지 않아, uvicorn 이 kill_timeout 내내 기다렸다. 신호 때 정상 종료(마지막 결과 프레임)시킨다 — GET 대기 스트림을
        #   sse_starlette 가 닫는 것과 같은 자리다. 진행 중인 도구 호출은 건드리지 않는다(그건 끝날 때까지 기다린다).
        try:
            from open_proxy_mcp.maintenance import close_listen_streams
            close_listen_streams()
        except Exception:                 # noqa: BLE001
            pass

    class _Server(uvicorn.Server):
        def handle_exit(self, sig, frame):
            import asyncio
            # 261019: **두 번째 신호가 SIGTERM 이어도 강제 종료로 본다.** uvicorn 은 두 번째 SIGINT 만 강제 종료(force_exit)로
            #   치는데, fly 는 SIGINT → kill_timeout(90초) 뒤 **SIGTERM** → 다시 5초 뒤 VM 강제 종료 순이다. 그래서 SIGTERM 이 와도
            #   연결을 계속 기다리다 VM 째로 죽었다(「Virtual machine exited abruptly」 — atexit 의 사용 기록 flush 도 못 감).
            #   첫 신호가 SIGTERM 이면 종전처럼 정상 종료로 시작한다.
            if self.should_exit and sig == signal.SIGTERM:
                self.force_exit = True
            try:
                loop = asyncio.get_running_loop()
            except RuntimeError:          # 루프 밖(시험·직접 호출) — 끊긴 일이 없으니 바로 부른다
                loop = None
            if loop is None:
                _tell_usage()
            else:
                try:
                    loop.call_soon_threadsafe(_tell_usage)
                except RuntimeError:      # 루프가 이미 닫혔다 — atexit 의 flush 가 남은 것을 쓴다
                    pass
            super().handle_exit(sig, frame)
            # 261019: **강제 종료 표시만으로는 끝나지 않는다** — 남은 연결을 끊는다. uvicorn 은 force_exit 이면 연결·작업 기다림은
            #   건너뛰지만 그다음 `asyncio.Server.wait_closed()` 를 부르고, 파이썬 3.12 의 그것은 **열린 연결이 모두 닫힐 때까지** 기다린다.
            #   로컬 실측(261019): 끝나지 않는 스트림 하나를 연 채 SIGINT → SIGTERM 을 주면 force_exit=True 인데도 서버 작업이
            #   `base_events.py:wait_closed` 에서 멈춰 있었다(두 번째 SIGINT 도 같다). 그래서 강제 종료가 정해지면 남은 연결의 전송을
            #   끊는다(abort) — 어차피 몇 초 뒤 VM 째로 죽을 연결이고, 끊기면 wait_closed 가 풀려 프로세스가 스스로 끝난다.
            if self.force_exit and loop is not None:
                try:
                    loop.call_soon_threadsafe(self._abort_connections)
                except RuntimeError:      # 루프가 이미 닫혔다 — 기다릴 연결도 없다
                    pass

        def _abort_connections(self) -> None:
            for conn in list(self.server_state.connections):
                transport = getattr(conn, "transport", None)
                try:
                    if transport is not None:
                        transport.abort()
                except Exception:         # noqa: BLE001 — 한 연결 때문에 나머지를 못 끊으면 안 된다
                    pass

    return _Server


if __name__ == "__main__":
    main()
