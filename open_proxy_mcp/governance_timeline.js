// Six event tracks share one half-year axis. The selection opens the dated filings.
function renderGovernanceTimeline(view) {
  const root = el("agenda");
  const title = textNode("h2", view.company + " · 경영권 분쟁 관련 공시 타임라인");
  const note = textNode("p",view.start + " — " + view.end + " · 공시 접수일 기준","muted");
  const matrix = textNode("div","","timeline-grid");
  const detail = textNode("section","","timeline-detail");
  detail.setAttribute("aria-live","polite");
  const periods = [...new Set(view.events.map(half))];
  function half(event) {
    return event.day.slice(0,4) + (Number(event.day.slice(5,7)) <= 6 ? " 상반기" : " 하반기");
  }
  const table = document.createElement("table");
  const head = table.createTHead().insertRow();
  for (const label of ["사건 유형", ...periods]) {
    const cell = textNode("th",label);
    cell.scope = "col"; head.append(cell);
  }
  const body = table.createTBody();
  const selections = [];
  let active = null;
  function choose(entry) {
    active?.setAttribute("aria-pressed","false");
    active = entry.control;
    active.setAttribute("aria-pressed","true");
    detail.replaceChildren(textNode("h3",entry.period+" · "+entry.track+" ("+entry.events.length+"건)"));
    const list = document.createElement("ol");
    list.className = "timeline-events";
    for (const ev of entry.events) {
      const li = document.createElement("li");
      const link = filingLink(ev.title,ev.receipt);
      useHostForLink(link);
      li.append(textNode("time",ev.day),link);
      if (ev.detail || ev.actor) li.append(textNode("span",ev.detail || ev.actor,"muted"));
      list.append(li);
    }
    detail.append(list);
    resize();
  }
  for (const track of view.tracks) {
    const row=body.insertRow();
    const heading=textNode("th",track);
    heading.scope="row"; row.append(heading);
    for (const period of periods) {
      const cell=row.insertCell();
      const events=view.events.filter(e=>e.track===track && half(e)===period);
      if (!events.length) { cell.textContent="—"; continue; }
      const entry={period,track,events};
      entry.control=button(events.length+"건",()=>choose(entry),false);
      entry.control.setAttribute("aria-label",period+" "+track+" "+events.length+"건");
      const featured = events.find(e=>/결과보고서|주주총회결과|철회|판결/.test(e.title)) || events[0];
      const caption = featured.detail.split(" · ")[0] || featured.title.replace(/^주요사항보고서\((.*)\)$/,"$1");
      const label = textNode("span",caption,"timeline-caption");
      entry.control.title = caption;
      entry.control.prepend(label);
      cell.append(entry.control); selections.push(entry);
    }
  }
  matrix.append(table);
  root.replaceChildren(title,note,matrix,detail);
  for (const warning of view.warnings || []) root.append(textNode("p",warning,"muted"));
  opmFigureCopy(root,title,".timeline-grid table",()=>["DART"]);
  choose(selections.find(s=>s.period===periods[0] && s.track==="공개매수") || selections[0]);
}
