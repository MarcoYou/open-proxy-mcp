// The label and bar share a table cell so small values remain readable on narrow screens.
function renderPeerFinancials(view) {
  const root = el("agenda");
  const issuers = view.issuers;
  const title = textNode("h2", "주요 재무지표 비교");
  const toolbar = textNode("div", "", "peer-controls chart-toolbar");
  const label = textNode("label", "지표 ");
  const select = document.createElement("select");
  select.add(new Option("공통 지표 비교", "overview"));
  for (const [key, name] of Object.entries(view.metrics)) select.add(new Option(name, key));
  select.value = view.metric;
  label.append(select);
  let tableOnly = false;
  const toggle = button("표 보기", () => {tableOnly = !tableOnly; draw();}, false);
  toolbar.append(label,toggle);
  const figure = textNode("section", "", "peer-figure");
  const sources = document.createElement("details");
  sources.append(textNode("summary", "원문·계산 기준"));
  for (const issuer of issuers) {
    const section = document.createElement("section");
    section.append(textNode("strong",issuer.name));
    for (const receipt of issuer.receipts) {
      const link = filingLink("사업보고서 원문",receipt);
      useHostForLink(link);
      section.append(" · ",link);
    }
    for (const note of compactChartNotes(issuer.warnings.filter(n => !/총차입금|차입금의존도/.test(n)))) section.append(textNode("p",note));
    sources.append(section);
  }

  function draw() {
    const key = select.value;
    const overview = key === "overview";
    const market = view.market_metrics.includes(key);
    const years = [...new Set(issuers.flatMap(i => i.annual.map(r => r.year)))].sort((a,b) => b-a);
    const common = years.find(year => issuers.every(i => i.annual.some(r => r.year === year)));
    const year = common ?? years[0];
    const dates = [...new Set(issuers.map(i => i.price_date).filter(Boolean))].sort().reverse();
    const labels = overview ? (view.overview || ["revenue_krw", "operating_profit_krw", "fcf_krw", "dividend_paid_krw",
      ...view.market_metrics.filter(k => ["per_ttm", "pbr_mrq"].includes(k))]) : market ? dates : years;
    const basis = value => ({CFS:"연결",OFS:"별도"})[value] || "";
    const unitFor = metric => metric.endsWith("_krw") ? "억원" : metric.endsWith("_pct") ? "%" : "배";
    const grid = labels.map(p => issuers.map(i => {
      if (overview) return view.market_metrics.includes(p) ? i.market[p] : i.annual.find(r => r.year === year)?.[p];
      return market ? (p === i.price_date ? i.market[key] : null) : i.annual.find(r => r.year === p)?.[key];
    }));
    const values = grid.flat().filter(Number.isFinite);
    const table = document.createElement("table");
    table.append(textNode("caption",overview ? "공통 지표" + (year ? " · FY" + year : "") : view.metrics[key]+" · "+unitFor(key)));
    const head = table.createTHead().insertRow();
    function header(row, name, scope) {
      const h=textNode("th",name); h.scope=scope; row.append(h); return h;
    }
    header(head,overview ? "지표" : market?"종가 기준일":"사업연도","col");
    for (const i of issuers) {
      const th = header(head,i.name,"col");
      if (!market) {
        const bases = [...new Set(i.annual.filter(r => !overview || r.year === year).map(r => basis(r.basis)).filter(Boolean))];
        th.append(textNode("small",[i.fiscal_month ? i.fiscal_month+"월 결산" : "",bases.length === 1 ? bases[0] : ""].filter(Boolean).join(" · ")));
      }
    }
    const body=table.createTBody();
    labels.forEach((p,y)=>{
      const unit = unitFor(overview ? p : key);
      const scale = unit === "억원" ? 1e8 : 1;
      const comparable = overview ? grid[y].filter(Number.isFinite) : values;
      const low = Math.min(0, ...comparable), high = Math.max(0, ...comparable);
      const span = high - low || 1, zero = -100 * low / span;
      const row=body.insertRow();
      header(row,overview ? view.metrics[p] + " (" + unit + ")" : market ? String(p).replace(/^(\d{4})(\d{2})(\d{2})$/,"$1.$2.$3") : "FY"+p,"row");
      grid[y].forEach((val,x)=>{
        const cell=row.insertCell();
        if (!Number.isFinite(val)) {
          cell.textContent="—"; cell.setAttribute("aria-label","자료 없음 또는 산출 불가"); return;
        }
        const amount=val/scale;
        const decimals=scale>1 && Math.abs(amount)>=100 ? 0 : unit==="%" ? 1 : 2;
        const formatted=amount!==0 && Math.abs(amount)<10**(-decimals) ? amount.toLocaleString("ko-KR",{maximumSignificantDigits:2})
          : amount.toLocaleString("ko-KR",{maximumFractionDigits:decimals});
        cell.append(textNode("span",formatted));
        const issuer = issuers[x];
        if (overview && view.market_metrics.includes(p) && issuer.price_date && dates.length > 1)
          cell.append(textNode("small",issuer.price_date));
        if (!overview && !market && new Set(issuer.annual.map(r => r.basis)).size > 1)
          cell.append(textNode("small",basis(issuer.annual.find(r => r.year === p)?.basis)));
        cell.title=val.toLocaleString("ko-KR",{maximumFractionDigits:6})+(scale>1?"원":unit);
        if (!tableOnly) {
          const rail=textNode("span","","peer-rail");
          rail.setAttribute("aria-hidden","true");
          const bar=document.createElement("i"), axis=document.createElement("b");
          axis.style.left=zero+"%";
          bar.style.left=(val<0 ? zero+100*val/span : zero)+"%";
          bar.style.width=100*Math.abs(val)/span+"%";
          bar.style.backgroundColor=["var(--gain)","var(--accent)","var(--flow-revenue)"][x%3];
          rail.append(bar,axis);cell.append(rail);
        }
      });
    });
    figure.replaceChildren(table);
    if (overview && view.market_metrics.length && dates.length === 1)
      figure.append(textNode("p","투자배수 · " + String(dates[0]).replace(/^(\d{4})(\d{2})(\d{2})$/,"$1.$2.$3") + " 종가 기준","muted"));
    if (!values.length) figure.append(textNode("p","이 지표의 비교값을 확인할 수 없습니다.","muted"));
    toggle.textContent=tableOnly ? "막대 보기" : "표 보기";
    toggle.setAttribute("aria-pressed",String(tableOnly));
    resize();
  }
  select.addEventListener("change",draw);
  root.replaceChildren(title,toolbar,figure,sources);
  draw();
  opmFigureCopy(root,title,".peer-figure table",()=>view.market_metrics.length && (select.value === "overview" || view.market_metrics.includes(select.value)) ? ["DART","한국거래소"] : ["DART"]);
}

function compactChartNotes(notes) {
  const groups=new Map();
  for (const note of notes) {
    const match=/^(\d{4})년\s+(.+)$/.exec(note);
    const key=match ? match[2] : note;
    if (!groups.has(key)) groups.set(key,new Set());
    if (match) groups.get(key).add(match[1]);
  }
  return [...groups].map(([text,years])=>years.size ? [...years].sort().join("·")+"년 "+text : text);
}
