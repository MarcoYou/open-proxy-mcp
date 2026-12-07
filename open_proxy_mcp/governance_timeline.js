// Half-years run down the table; each event track keeps its own column.
function renderGovernanceTimeline(view) {
  const root = el("agenda");
  const title = textNode("h2", view.company + " · 경영권 분쟁 관련 공시 타임라인");
  const note = textNode("p",view.start + " — " + view.end + " · 공시 접수일 기준","muted");
  const matrix = textNode("div","","timeline-grid");
  const detail = textNode("section","","timeline-detail");
  detail.setAttribute("aria-live","polite");
  const newestFirst = [...view.events].sort((a, b) =>
    b.day.localeCompare(a.day) || b.receipt.localeCompare(a.receipt));
  const periods = new Map();
  for (const event of newestFirst) {
    const period = half(event);
    if (!periods.has(period)) periods.set(period, new Map());
    const tracks = periods.get(period);
    if (!tracks.has(event.track)) tracks.set(event.track, []);
    tracks.get(event.track).push(event);
  }
  function half(event) {
    return event.day.slice(0,4) + (Number(event.day.slice(5,7)) <= 6 ? " 상반기" : " 하반기");
  }
  const table = document.createElement("table");
  table.setAttribute("aria-label", "반기별 경영권 분쟁 공시 · 최신순");
  table.style.minWidth = (6 + view.tracks.length * 6) + "rem";
  const head = table.createTHead().insertRow();
  for (const label of ["반기", ...view.tracks]) {
    const cell = textNode("th",label);
    cell.scope = "col"; head.append(cell);
  }
  const body = table.createTBody();
  let initial;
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
  for (const [period, tracks] of periods) {
    const row = body.insertRow();
    const heading = textNode("th", period);
    heading.scope = "row";
    row.append(heading);
    for (const track of view.tracks) {
      const cell = row.insertCell();
      const events = tracks.get(track);
      if (!events) { cell.textContent = "—"; continue; }
      const latest = events[0];
      const entry = {period, track, events};
      const caption = latest.detail?.split(" · ")[0] || latest.title.replace(/^주요사항보고서\((.*)\)$/, "$1");
      entry.control = button("", () => choose(entry), false);
      entry.control.setAttribute("aria-label", period+" "+track+" "+events.length+"건 · 최근 "+latest.day+" "+caption);
      entry.control.title = latest.day + " · " + caption;
      entry.control.append(textNode("span", caption, "timeline-caption"),
        textNode("small", latest.day.slice(5).replace("-", ".") + " · " + events.length + "건"));
      cell.append(entry.control);
      if (latest === newestFirst[0]) initial = entry;
    }
  }
  matrix.append(table);
  root.replaceChildren(title,note,matrix,detail);
  for (const warning of view.warnings || []) root.append(textNode("p",warning,"muted"));
  opmFigureCopy(root,title,".timeline-grid table",()=>["DART"]);
  if (initial) choose(initial);
}
