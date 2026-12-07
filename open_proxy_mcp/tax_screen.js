// The table and every filter use the full market query, including after pagination.
function renderTaxScreen(view) {
  if (view.mode === "exchange") return renderExchangeRoster(view);
  const root = el("agenda");
  const title = textNode("h2", "주가누르기방지법 사전 점검");
  const notice = textNode("p", "", "muted");
  notice.setAttribute("role", "status");
  const controls = document.createElement("form");
  controls.className = "tax-filter-form";
  controls.id = "tax-screen-filters";
  controls.hidden = true;
  const fields = {};
  const params = textNode("div","","tax-filter-grid");
  const extra = textNode("div","","tax-filter-grid");
  function field(parent, key, label, options, type="text") {
    const wrap = textNode("label", label);
    const input = document.createElement(options ? "select" : "input");
    if (options) {
      for (const [value, name] of options) input.add(new Option(name, value));
    } else {
      input.type = type;
      if (type === "number") { input.min = "0"; input.step = "any"; }
    }
    input.value = view.filters[key] ?? "";
    wrap.append(input); parent.append(wrap); fields[key] = input;
  }
  field(params,"company","회사명·종목코드",null,"search");
  field(params,"market","시장",[["all","전체 시장"],["KOSPI","코스피"],["KOSDAQ","코스닥"]]);
  field(params,"group","조사 대상",Object.entries(view.groups));
  field(params,"designated","거래소 저PBR 지정",[["","전체"],["true","등재"],["false","미등재"]]);
  field(extra,"industry","업종");
  field(extra,"increased_dividend","보통주 주당배당",[["","전체"],["true","전년보다 증가"],["false","유지·감소"]]);
  field(extra,"min_pbr","최소 PBR",null,"number");
  field(extra,"max_pbr","최대 PBR",null,"number");
  const more = textNode("details","");
  more.append(textNode("summary","업종·PBR·배당 조건"), extra);
  more.open = Boolean(view.filters.industry || view.filters.min_pbr != null ||
                      view.filters.max_pbr != null || view.filters.increased_dividend != null);
  const apply = textNode("button","조건 적용"); apply.type = "submit";
  const actions = textNode("div","","tax-filter-actions");
  actions.append(apply); controls.append(params,more,actions);
  const filterToggle = button("검색·필터",()=>{
    controls.hidden = !controls.hidden;
    filterToggle.setAttribute("aria-expanded",String(!controls.hidden));
    if (!controls.hidden) fields.company.focus();
    resize();
  });
  filterToggle.setAttribute("aria-controls",controls.id);
  filterToggle.setAttribute("aria-expanded","false");
  controls.addEventListener("keydown",event=>{
    if (event.key === "Escape") { event.preventDefault(); filterToggle.click(); filterToggle.focus(); }
  });
  function link(label, url) {
    const a = textNode("a", label);
    a.href = url; a.target = "_blank"; a.rel = "noopener noreferrer";
    useHostForLink(a); return a;
  }
  function evidence(row) {
    const box = textNode("div","","tax-evidence");
    box.append(textNode("h3","최대주주와 산출 근거"));
    const owner = row.owner || {}, book = owner.book;
    if (owner.message) box.append(textNode("p",owner.message,"muted"));
    if (owner.basis) box.append(textNode("p","최대주주 기준 "+owner.basis));
    for (const h of owner.holders || []) {
      const line = textNode("p","");
      line.append(link(h.name, h.source)," · "+h.kind);
      if (h.age && h.age_source) line.append(" · ",link(h.age,h.age_source));
      if (h.shares != null) line.append(" · 보통주 "+h.shares.toLocaleString("ko-KR")+"주");
      box.append(line);
    }
    if (book) {
      const line = textNode("p",book.basis+" 결산 · ");
      line.append(link(book.equity_basis,book.equity_source)," "+won(book.equity_krw)+" ÷ ",
        link("자기주식 제외 "+book.outstanding_shares.toLocaleString("ko-KR")+"주",book.shares_source));
      box.append(line,textNode("p","주식 종류별 권리 차이와 세무 조정을 반영하기 전의 주당 평균입니다.","muted"));
      if (book.quote_date) box.append(textNode("p",book.quote_date+" 거래소 종가 "+won(book.price_krw)));
      for (const h of owner.holders) if (h.book_value_krw != null) {
        box.append(textNode("p",h.name+" 보유분 · 시가 "+won(h.market_value_krw)+" → 장부 "+won(h.book_value_krw)));
      }
    }
    if (owner.holders?.some(h=>h.matched_prior_position === false)) box.append(textNode("p","이전 결산기와 같은 보유 수량을 확인할 수 없어 해당 주주의 보유분 환산액을 생략했습니다.","muted"));
    const designation = row.designated == null ? "거래소 지정 미확인" : row.designated ? "거래소 지정" : "거래소 미지정";
    box.append(textNode("h3","후보 판단 근거"),textNode("p",[row.legal_status,row.ticker,row.market,
      row.pbr_month && "PBR "+row.pbr_month,designation].filter(Boolean).join(" · ")));
    const tags = row.groups.filter(key=>key !== "unknown").map(key=>view.groups[key]);
    if (tags.length) box.append(textNode("p",tags.join(" · ")));
    if (row.designation) {
      const d = row.designation;
      box.append(link(d.published_on+" 거래소 공표 · PBR "+d.pbr, view.sources["거래소 지정 명단"]));
    }
    if (row.observed_halves) {
      box.append(textNode("p",row.industry+" · 상위 절반 "+row.top_halves+"회 · 하위 25% 밖 "+row.above_bottom_halves+"회"));
      box.append(textNode("p", row.ranks.map(r=>r.day.slice(0,4)+"."+r.day.slice(4,6)+" "+r.best+
        (r.worst === r.best ? "" : "–"+r.worst)+"/"+r.peers+"위").join(" · "),"muted"));
    } else box.append(textNode("p","업종 순위를 확인할 반기 자료가 없습니다.","muted"));
    if (row.dividend) {
      const d = row.dividend;
      const line = textNode("p", "보통주 주당배당 ");
      d.urls.forEach((u,i)=>{
        if (i) line.append(" → ");
        line.append(link(d.dates[i].slice(0,4)+"년 "+[d.prior_amount,d.amount][i].toLocaleString("ko-KR")+"원",u));
      }); box.append(line);
    }
    if (row.plan) box.append(link(row.plan.date+" "+row.plan.title,row.plan.url));
    if (row.distress) box.append(link(row.distress.date+" "+row.distress.reason,row.distress.url));
    for (const c of row.decisions) box.append(link(c.event_date+" 거래 · "+c.decision_date+" "+c.authority+" · "+c.reason,c.url));
    return box;
  }
  function won(value) {
    return value == null ? "미확인" : value.toLocaleString("ko-KR")+"원";
  }
  function position(value) {
    if (value == null) return "미확인";
    if (Math.abs(value) < 100000000) return won(value);
    return (value/100000000).toLocaleString("ko-KR",{maximumFractionDigits:1})+"억원";
  }
  const results = textNode("div","","tax-results");
  const columnKey = textNode("div","","tax-grid-key");
  columnKey.setAttribute("aria-hidden","true");
  const valueKey = textNode("div","","tax-value-key");
  for (const key of ["평가 단위","시가","장부 순자산"]) valueKey.append(textNode("span",key));
  columnKey.append(textNode("span","회사"),textNode("span","최대주주 · 지분율"),valueKey);
  results.append(columnKey);
  for (const [index,row] of view.rows.entries()) {
    const issuer = textNode("section","","tax-issuer");
    const owner = row.owner || {}, book = owner.book || {};
    const holders = owner.holders?.length ? owner.holders : [{}];
    const detail = textNode("div","","tax-detail");
    detail.id = "tax-issuer-evidence-"+index;
    detail.hidden = true;
    const trigger = button(row.company,()=>{
      detail.hidden = !detail.hidden;
      trigger.setAttribute("aria-expanded",String(!detail.hidden));
      if (!detail.hidden) showOwnerEvidence(detail,row.ticker || row.company,owner);
      resize();
    });
    trigger.className = "tax-company";
    trigger.setAttribute("aria-controls",detail.id);
    trigger.setAttribute("aria-expanded","false");
    trigger.setAttribute("aria-label",row.company+" 공시 근거");
    const identity = textNode("header","","tax-identity");
    const rank = view.group === "borderline" && row.observed_halves ? " · 상위 "+row.top_halves+"/"+row.observed_halves+"반기" : "";
    identity.append(trigger,textNode("span","PBR "+row.raw_pbr+rank,"tax-pbr"));
    const parties = textNode("div","","tax-parties");
    for (const h of holders) {
      const party = textNode("div","","tax-party");
      const holder = textNode("div","","tax-holder");
      const name = textNode("strong",h.name || "최대주주 미확인");
      const kind = h.kind === "미확인" ? "유형 미확인" : h.kind;
      const type = [kind,h.age || (kind === "개인" ? "나이 미확인" : "")].filter(Boolean).join(" · ");
      const stake = textNode("span",h.stake_pct == null ? "지분율 미확인" : h.stake_pct+"%","tax-stake");
      if (h.name) holder.append(textNode("span","최대주주","tax-holder-label"));
      holder.append(name,textNode("span",type,"tax-holder-type"),stake);
      const matrix = textNode("table","","tax-valuation");
      matrix.setAttribute("aria-label",row.company+" "+(h.name || "최대주주")+" 시가와 장부 순자산 비교");
      const colgroup=document.createElement("colgroup");
      for (let i=0;i<3;i++) colgroup.append(document.createElement("col"));
      matrix.append(colgroup);
      const header = matrix.createTHead().insertRow();
      for (const key of ["평가 단위","시가","장부 순자산"]) {
        const th=textNode("th",key); th.scope="col"; header.append(th);
      }
      const body = matrix.createTBody();
      for (const [unit,market,net] of [["주당",won(book.price_krw),won(book.bps_krw)],
                                       ["보유분",position(h.market_value_krw),position(h.book_value_krw)]]) {
        const tr=body.insertRow(), th=textNode("th",unit);
        th.scope="row"; tr.append(th);
        for (const value of [market,net]) tr.insertCell().textContent=value;
      }
      const comparison=textNode("div","","tax-comparison");
      comparison.append(matrix);
      party.append(holder,comparison); parties.append(party);
    }
    const dates = [book.quote_date && "종가 "+book.quote_date,book.basis && "결산 "+book.basis].filter(Boolean);
    if (dates.length) parties.lastElementChild.querySelector(".tax-comparison").append(textNode("p",dates.join(" · "),"tax-dates"));
    detail.append(evidence(row));
    issuer.append(identity,parties,detail); results.append(issuer);
  }
  const filters = view.filters;
  const applied = [filters.company, filters.market !== "all" && filters.market,
    filters.designated != null && (filters.designated ? "거래소 등재" : "거래소 미등재"),
    filters.industry, filters.min_pbr != null && "PBR ≥ "+filters.min_pbr,
    filters.max_pbr != null && "PBR ≤ "+filters.max_pbr,
    filters.increased_dividend != null && (filters.increased_dividend ? "배당 증가" : "배당 유지·감소")].filter(Boolean);
  const summary=textNode("div","","tax-query-summary"); summary.tabIndex=-1;
  summary.append(textNode("span",view.groups[view.group]),textNode("strong",view.matched.toLocaleString("ko-KR")+"개사"));
  const toolbar=textNode("div","","tax-toolbar");
  if (applied.length) summary.append(textNode("span",applied.join(" · "),"tax-applied"));
  toolbar.append(summary,filterToggle);
  const pager = textNode("div","","tax-pager");
  const prior=button("이전",()=>query(Math.max(0,view.offset-view.limit),view.filters));
  const next=button("다음",()=>query(view.next_offset,view.filters));
  prior.disabled=view.offset===0; next.disabled=view.next_offset==null;
  if (view.matched > view.limit) pager.append(prior,textNode("span",(Math.floor(view.offset/view.limit)+1)+" / "+Math.ceil(view.matched/view.limit)),next);
  const foot=textNode("details","","tax-foot"); foot.append(textNode("summary","판단 기준과 원문"));
  for (const message of [view.limits,view.peer_basis,view.decision_coverage]) foot.append(textNode("p",message));
  for (const [label,url] of Object.entries(view.sources)) foot.append(link(label,url));
  for (const source of view.law) foot.append(link(source.version,source.url));
  foot.querySelector("summary").after(textNode("p","국회 의결안 · "+view.effective+" 이후 최대주주 등의 상속·증여분"));
  const context = textNode("p",view.as_of+" 조회 · 장부액은 세무 조정 전 기준","tax-context");
  root.replaceChildren(title,context,toolbar);
  root.append(controls,notice);
  for (const warning of view.warnings) root.append(textNode("p",warning));
  if (view.rows.length) root.append(results);
  else root.append(textNode("p",["applied","exempt"].includes(view.group)
    ? "조회 범위에서 개별 거래에 대한 공개 결정 원문이 확인된 사례가 없습니다." : "확인된 자료에서 이 조건을 충족한 회사가 없습니다."));
  if (pager.childElementCount) root.append(pager);
  root.append(foot);
  if (view.rows.length) opmFigureCopy(root,title,".tax-results",()=>["한국거래소","DART"]);
  let pending = false;
  async function query(offset, filters) {
    if (pending) return;
    pending=true; apply.disabled=true;
    notice.textContent="전체 시장에서 조건을 확인하고 있습니다.";
    try {
      const args={view:"주가누르기방지법",format:"json",tax_filters:filters,offset,max_hits:view.limit};
      const result = bridgeTools ? await bridgeRequest("tools/call",{name:"screener",arguments:args})
        : await window.openai.callTool("screener",args);
      const payload = result?.structuredContent?.result ?? result?.result ?? result?.content?.find(x=>x.type==="text")?.text;
      const updated = typeof payload === "string" ? JSON.parse(payload) : payload;
      if (!updated || !Array.isArray(updated.rows)) throw new Error(updated?.message || "조회 응답을 확인할 수 없습니다.");
      if (root.contains(notice)) { renderTaxScreen(updated); root.querySelector(".tax-query-summary")?.focus(); resize(); }
    } catch (error) {
      notice.textContent="조건 조회를 마치지 못했습니다. 다시 조회해 주세요.";
    } finally { pending=false; apply.disabled=false; }
  }
  controls.addEventListener("input",()=>fields.max_pbr.setCustomValidity(""));
  controls.addEventListener("submit",event=>{
    event.preventDefault();
    const filters={};
    for (const [key,input] of Object.entries(fields)) {
      const value=input.value.trim();
      if (value) filters[key]=input.type==="number" ? Number(value) :
        ["designated","increased_dividend"].includes(key) ? value==="true" : value;
    }
    if (filters.min_pbr != null && filters.max_pbr != null && filters.min_pbr>filters.max_pbr) {
      fields.max_pbr.setCustomValidity("최대 PBR을 최소 PBR 이상으로 입력하세요.");
      fields.max_pbr.reportValidity(); return;
    }
    query(0,filters);
  });
  resize();
}

function rosterSource(label,url) {
  const a=textNode("a",label);
  a.href=url; a.target="_blank"; a.rel="noopener noreferrer"; useHostForLink(a);
  return a;
}

async function showOwnerEvidence(cell,company,shownOwner) {
  if (cell.dataset.ownerLoaded) return;
  cell.dataset.ownerLoaded="pending";
  const box=textNode("div","","tax-evidence");
  const status=textNode("p",shownOwner ? "최근 승계 공시 확인 중…" : "최대주주 공시 확인 중…","muted");
  status.setAttribute("role","status"); box.append(status); cell.append(box);
  try {
    const args={company,scope:"owner_profile",format:"json"};
    const result=bridgeTools ? await bridgeRequest("tools/call",{name:"ownership_structure",arguments:args}) :
      await window.openai.callTool("ownership_structure",args);
    const payload=result?.structuredContent?.result ?? result?.result ?? result?.content?.find(x=>x.type==="text")?.text;
    const profile=typeof payload === "string" ? JSON.parse(payload) : payload;
    if (!profile || !Array.isArray(profile.holders)) throw new Error(profile?.message || "공시 조회 미완료");
    status.textContent="최대주주 · 공시 기준 "+(profile.basis || "미확인");
    const additional = profile.holders.filter(h=>!shownOwner || shownOwner.basis !== profile.basis ||
      !shownOwner.holders?.some(s=>s.name===h.name && s.kind===h.kind && s.age===h.age && s.source===h.source &&
        s.kind_source===h.kind_source && s.age_source===h.age_source));
    if (shownOwner && !additional.length) status.textContent="";
    for (const h of additional) {
      const line=textNode("p",""); line.append(rosterSource(h.name,h.source)," · ",h.kind_source ? rosterSource(h.kind,h.kind_source) : h.kind);
      if (h.age) line.append(" · ",rosterSource(h.age,h.age_source)," ("+profile.as_of+" 기준)");
      else if (h.kind === "개인") line.append(" · 나이 미확인");
      box.append(line);
    }
    if (!profile.holders.length) box.append(textNode("p","공시상 최대주주 본인 미확인"));
    box.append(textNode(shownOwner ? "h3" : "strong","최근 3년 승계 단서"));
    for (const e of profile.events) box.append(rosterSource(e.day+" "+e.name+" · "+e.reason,e.source));
    box.append(textNode("p",profile.events.length ? profile.evidence_coverage : "조회한 정기보고서 최대주주 변동사유에서 상속·증여 단서 미확인.","muted"));
    if (profile.partial) box.append(textNode("p","공시 일부 조회 미완료","muted"));
    cell.dataset.ownerLoaded="done";
  } catch(error) {
    status.textContent=shownOwner ? "최근 승계 공시를 확인하지 못했습니다." : "최대주주 자료를 확인하지 못했습니다.";
    const retry=button("다시 조회",()=>{box.remove(); delete cell.dataset.ownerLoaded; showOwnerEvidence(cell,company,shownOwner);});
    box.append(retry);
  }
  resize();
}

function renderExchangeRoster(view) {
  const root=el("agenda");
  const title=textNode("h2","거래소 공표 저PBR 기업");
  const search=document.createElement("input");
  search.placeholder="회사명 검색"; search.setAttribute("aria-label","회사명 검색");
  const market=document.createElement("select"); market.setAttribute("aria-label","시장");
  market.add(new Option("전체 시장",""));
  for (const m of new Set(view.rows.map(r=>r.market))) market.add(new Option(m,m));
  const toolbar=textNode("div","","tax-controls"); toolbar.append(search,market);
  const summary=textNode("p","","muted");
  const content=textNode("div","");
  const pager=textNode("div","","tax-pager");
  let page=0;
  function draw() {
    const rows=view.rows.filter(r=>(!market.value || market.value===r.market) && r.company.includes(search.value.trim()));
    summary.textContent=view.retrieved_at.slice(0,10)+" 조회 · "+rows.length+"개사";
    const table=textNode("table","","tax-list");
    const header=table.createTHead().insertRow();
    for (const name of ["회사","시장","공표 PBR","공표일"]) header.append(textNode("th",name));
    const body=table.createTBody();
    for (const r of rows.slice(page*15,(page+1)*15)) {
      const tr=body.insertRow(), detail=body.insertRow(); detail.hidden=true;
      const cell=detail.insertCell(); cell.colSpan=4;
      cell.append(textNode("p",r.gics_sector+" · PBR 기준일 "+r.pbr_as_of+" · 결산월 "+r.closing_month),
        rosterSource("KIND 공표 원문",view.source));
      const trigger=button(r.company,()=>{
        detail.hidden=!detail.hidden; trigger.setAttribute("aria-expanded",String(!detail.hidden));
        if (!detail.hidden) showOwnerEvidence(cell,r.company);
        resize();
      });
      trigger.setAttribute("aria-expanded","false"); tr.insertCell().append(trigger);
      for (const v of [r.market,r.pbr,r.published_on]) tr.insertCell().textContent=v;
    }
    content.replaceChildren(table); pager.replaceChildren();
    if (rows.length>15) {
      const prev=button("이전",()=>{page--; draw();}), next=button("다음",()=>{page++; draw();});
      prev.disabled=!page; next.disabled=(page+1)*15>=rows.length;
      pager.append(prev,textNode("span",(page+1)+" / "+Math.ceil(rows.length/15)),next);
    }
    resize();
  }
  search.oninput=market.onchange=()=>{page=0;draw();};
  root.replaceChildren(title,toolbar,summary,content,pager,rosterSource("한국거래소 공표 명단",view.source));
  draw();
  if (view.rows.length) opmFigureCopy(root,title,".tax-list",()=>["한국거래소"]);
}
