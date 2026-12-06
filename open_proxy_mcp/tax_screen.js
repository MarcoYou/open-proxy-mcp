// The table and every filter use the full market query, including after pagination.
function renderTaxScreen(view) {
  if (view.mode === "exchange") return renderExchangeRoster(view);
  const root = el("agenda");
  const title = textNode("h2", "주가누르기방지법 사전 점검");
  const notice = textNode("p", "", "muted");
  notice.setAttribute("role", "status");
  const controls = document.createElement("form");
  controls.className = "tax-controls";
  const fields = {};
  function field(key, label, options, type="text") {
    const wrap = textNode("label", label);
    const input = document.createElement(options ? "select" : "input");
    input.setAttribute("aria-label", label);
    if (options) {
      for (const [value, name] of options) input.add(new Option(name, value));
    } else {
      input.type = type;
      if (type === "number") { input.min = "0"; input.step = "any"; }
    }
    input.value = view.filters[key] ?? "";
    wrap.append(input);
    controls.append(wrap);
    fields[key] = input;
    return input;
  }
  field("group", "조사 대상", Object.entries(view.groups));
  field("market", "시장", [["all","전체 시장"],["KOSPI","코스피"],["KOSDAQ","코스닥"]]);
  field("designated", "거래소 저PBR 지정", [["","전체"],["true","등재"],["false","미등재"]]);
  field("company", "회사명·종목코드");
  const more = textNode("details","");
  more.append(textNode("summary","업종·PBR·배당 조건"));
  const extra = textNode("div","","tax-controls");
  for (const control of [
    field("industry","업종"),field("min_pbr","최소 PBR",null,"number"),
    field("max_pbr","최대 PBR",null,"number"),
    field("increased_dividend","보통주 주당배당", [["","전체"],["true","전년보다 증가"],["false","유지·감소"]])
  ]) extra.append(control.parentElement);
  more.append(extra);
  more.open = Boolean(view.filters.industry || view.filters.min_pbr != null ||
                      view.filters.max_pbr != null || view.filters.increased_dividend != null);
  controls.append(more);
  const apply = textNode("button", "조회"); apply.type = "submit"; controls.append(apply);
  function link(label, url) {
    const a = textNode("a", label);
    a.href = url; a.target = "_blank"; a.rel = "noopener noreferrer";
    useHostForLink(a); return a;
  }
  function evidence(row) {
    const box = textNode("div","","tax-evidence");
    box.append(textNode("strong", row.legal_status));
    const tags = row.groups.filter(key=>key !== "unknown").map(key=>view.groups[key]);
    if (tags.length) box.append(textNode("p", tags.join(" · ")));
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
  const table = textNode("table","","tax-list");
  const header = table.createTHead().insertRow();
  for (const name of ["종목","분기말 PBR","거래소 지정","상위 반기 (추정)"]) {
    const h=textNode("th",name); h.scope="col"; header.append(h);
  }
  const body = table.createTBody();
  for (const row of view.rows) {
    const tr = body.insertRow();
    const trigger = button(row.company,()=>{
      detail.hidden = !detail.hidden;
      if (!detail.hidden) showOwnerEvidence(cell,row.ticker || row.company);
      trigger.setAttribute("aria-expanded",String(!detail.hidden)); resize();
    });
    trigger.setAttribute("aria-expanded","false");
    tr.insertCell().append(trigger);
    tr.insertCell().textContent = row.raw_pbr;
    tr.insertCell().textContent = row.designated == null ? "미확인" : row.designated ? "등재" : "미등재";
    tr.insertCell().textContent = row.observed_halves ? row.top_halves+"/"+row.observed_halves+"회" : "미확인";
    const detail = body.insertRow(); detail.hidden = true;
    const cell = detail.insertCell(); cell.colSpan=4; cell.append(evidence(row));
    trigger.title = [row.ticker,row.market,row.pbr_month].filter(Boolean).join(" · ");
    cell.firstChild.prepend(textNode("p",trigger.title,"muted"));
  }
  const summary = textNode("p",view.as_of+" 조회 · "+view.groups[view.group]+" "+view.matched.toLocaleString("ko-KR")+"개사","muted");
  const pager = textNode("div","","tax-pager");
  const prior=button("이전",()=>query(Math.max(0,view.offset-view.limit),view.filters));
  const next=button("다음",()=>query(view.next_offset,view.filters));
  prior.disabled=view.offset===0; next.disabled=view.next_offset==null;
  if (view.matched) pager.append(prior,textNode("span",(Math.floor(view.offset/view.limit)+1)+" / "+Math.ceil(view.matched/view.limit)),next);
  const foot=textNode("details","","tax-foot"); foot.append(textNode("summary","판단 기준과 원문"));
  for (const message of [view.limits,view.peer_basis,view.decision_coverage]) foot.append(textNode("p",message));
  for (const [label,url] of Object.entries(view.sources)) foot.append(link(label,url));
  for (const source of view.law) foot.append(link(source.version,source.url));
  const period = textNode("p", "국회 의결안 · "+view.effective+" 이후 최대주주 등의 상속·증여분","muted");
  root.replaceChildren(title,period,controls,summary);
  for (const warning of view.warnings) root.append(textNode("p",warning));
  if (view.rows.length) root.append(table);
  else root.append(textNode("p",["applied","exempt"].includes(view.group)
    ? "조회 범위에서 개별 거래에 대한 공개 결정 원문이 확인된 사례가 없습니다." : "확인된 자료에서 이 조건을 충족한 회사가 없습니다."));
  root.append(pager,notice,foot);
  if (view.rows.length) opmFigureCopy(root,title,".tax-list",()=>["한국거래소","DART"]);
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
      if (root.contains(notice)) { renderTaxScreen(updated); resize(); }
    } catch (error) {
      notice.textContent="조건 조회를 마치지 못했습니다. 다시 조회해 주세요.";
    } finally { pending=false; apply.disabled=false; }
  }
  controls.addEventListener("submit",event=>{
    event.preventDefault();
    const filters={};
    for (const [key,input] of Object.entries(fields)) {
      const value=input.value.trim();
      if (value) filters[key]=input.type==="number" ? Number(value) :
        ["designated","increased_dividend"].includes(key) ? value==="true" : value;
    }
    if (filters.min_pbr != null && filters.max_pbr != null && filters.min_pbr>filters.max_pbr) {
      notice.textContent="최소 PBR이 최대 PBR보다 큽니다."; return;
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

async function showOwnerEvidence(cell,company) {
  if (cell.dataset.ownerLoaded) return;
  cell.dataset.ownerLoaded="pending";
  const box=textNode("div","","tax-evidence");
  const status=textNode("p","최대주주 공시 확인 중…","muted");
  status.setAttribute("role","status"); box.append(status); cell.append(box);
  try {
    const args={company,scope:"owner_profile",format:"json"};
    const result=bridgeTools ? await bridgeRequest("tools/call",{name:"ownership_structure",arguments:args}) :
      await window.openai.callTool("ownership_structure",args);
    const payload=result?.structuredContent?.result ?? result?.result ?? result?.content?.find(x=>x.type==="text")?.text;
    const profile=typeof payload === "string" ? JSON.parse(payload) : payload;
    if (!profile || !Array.isArray(profile.holders)) throw new Error(profile?.message || "공시 조회 미완료");
    status.textContent="최대주주 · 공시 기준 "+(profile.basis || "미확인");
    for (const h of profile.holders) {
      const line=textNode("p",""); line.append(rosterSource(h.name,h.source)," · ",h.kind_source ? rosterSource(h.kind,h.kind_source) : h.kind);
      if (h.age) line.append(" · ",rosterSource(h.age,h.age_source)," ("+profile.as_of+" 기준)");
      else if (h.kind !== "법인") line.append(" · 나이 미확인");
      box.append(line);
    }
    if (!profile.holders.length) box.append(textNode("p","공시상 최대주주 본인 미확인"));
    box.append(textNode("strong","최근 3년 승계 단서"));
    for (const e of profile.events) box.append(rosterSource(e.day+" "+e.name+" · "+e.reason,e.source));
    box.append(textNode("p",profile.events.length ? profile.evidence_coverage : "조회한 정기보고서 최대주주 변동사유에서 상속·증여 단서 미확인.","muted"));
    if (profile.partial) box.append(textNode("p","공시 일부 조회 미완료","muted"));
    cell.dataset.ownerLoaded="done";
  } catch(error) {
    status.textContent="최대주주 자료를 확인하지 못했습니다.";
    const retry=button("다시 조회",()=>{box.remove(); delete cell.dataset.ownerLoaded; showOwnerEvidence(cell,company);});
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
