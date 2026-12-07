// Stage counts are measured against the original population. Details use the preceding stage.
function renderScreeningFunnel(view) {
  const root = el("agenda");
  const stages = view.stages;
  const last = stages.length - 1;
  const heading = textNode("h2", view.title);
  const context = textNode("p", [view.as_of ? view.as_of + " 기준" : "분석 기준일 미입력", ...view.sources].join(" · "), "muted");
  const layout = textNode("div", "", "funnel-layout");
  const list = textNode("section", "", "funnel-stages");
  list.setAttribute("aria-label", "조건별 남은 기업");
  const detail = textNode("section", "", "funnel-detail");
  detail.id = "funnel-detail";
  detail.setAttribute("aria-live", "polite");
  const controls = [];
  const count = value => value.toLocaleString("ko-KR") + "곳";

  function candidates() {
    const rows = view.candidates;
    if (!rows.length) {
      return textNode("p", stages[last].remaining ? "확인된 기업 명단이 없습니다." : "모든 조건을 통과한 기업이 없습니다.", "muted");
    }
    const group = textNode("div", "", "funnel-results");
    const columns = [...new Set(rows.flatMap(row => Object.keys(row.metrics)))];
    const wrap = textNode("div", "", "funnel-table-wrap");
    wrap.tabIndex = 0;
    wrap.setAttribute("role","region");
    wrap.setAttribute("aria-label","최종 후보 비교");
    const table = document.createElement("table");
    const shown = rows.length < stages[last].remaining ? " · " + count(stages[last].remaining) + " 중 " + count(rows.length) + " 표시" : "";
    table.append(textNode("caption", "최종 후보" + shown));
    const header = table.createTHead().insertRow();
    for (const label of ["기업", "시가총액", ...columns]) {
      const cell = textNode("th", label);
      cell.scope = "col";
      header.append(cell);
    }
    const body = table.createTBody();
    for (const candidate of rows) {
      const row = body.insertRow();
      const company = textNode("th", candidate.name);
      company.scope = "row";
      if (candidate.rcept_no) {
        const link = filingLink(candidate.name, candidate.rcept_no);
        link.setAttribute("aria-label", candidate.name + " 근거 공시 열기");
        useHostForLink(link);
        company.replaceChildren(link);
      }
      row.append(company);
      const cap = row.insertCell();
      const amount = candidate.mktcap_krw;
      cap.textContent = amount == null ? "미확인" : funnelCap(amount);
      if (candidate.price_note) {
        const note = document.createElement("details");
        note.append(textNode("summary", "확인 필요"), textNode("p", candidate.price_note));
        cap.replaceChildren(note);
      }
      if (amount != null) cap.title = amount.toLocaleString("ko-KR") + "원";
      for (const column of columns) row.insertCell().textContent = candidate.metrics[column] ?? "—";
    }
    wrap.append(table);
    group.append(wrap, textNode("p", view.price_date ? "시가총액 · 한국거래소 " + view.price_date + " 종가 기준" : "시가총액 · 기준 거래일 미확인", "muted"));
    return group;
  }

  function selectStage(index) {
    controls.forEach((control, i) => control.setAttribute("aria-pressed", String(i === index)));
    const stage = stages[index];
    const stats = textNode("dl", "", "funnel-stats");
    const cells = [];
    if (index) {
      const previous = stages[index - 1].remaining;
      cells.push(["직전", previous], ["통과", stage.remaining]);
      if (stage.held == null) cells.push(["미통과·보류 합계", previous - stage.remaining]);
      else cells.push(["조건 미충족", previous - stage.remaining - stage.held], ["판단 보류", stage.held]);
    } else cells.push(["모집단", stage.remaining]);
    for (const [label, value] of cells) {
      const stat = document.createElement("div");
      stat.append(textNode("dt", label), textNode("dd", count(value)));
      stats.append(stat);
    }
    detail.replaceChildren(textNode("h3", stage.label), stats);
    if (stage.detail) detail.append(textNode("p", stage.detail));
    if (index === last) detail.append(candidates());
    resize();
  }
  stages.forEach((stage, index) => {
    const control = button("", () => selectStage(index), false);
    control.className = "funnel-stage";
    control.setAttribute("aria-controls", detail.id);
    const label = textNode("span", stage.label);
    if (stage.held > 0) label.append(textNode("small", "보류 " + count(stage.held)));
    const rail = textNode("span", "", "funnel-rail");
    rail.setAttribute("aria-hidden", "true");
    const bar = document.createElement("i");
    bar.style.width = (stages[0].remaining ? 100 * stage.remaining / stages[0].remaining : 0) + "%";
    rail.append(bar);
    control.append(label, textNode("strong", count(stage.remaining)), rail);
    controls.push(control);
    list.append(control);
  });
  layout.append(list, detail);
  root.replaceChildren(heading, context, layout);
  selectStage(last);
  opmFigureCopy(root, heading, ".funnel-stages,.funnel-results", () => [
    ...view.sources, ...(view.price_date ? ["한국거래소"] : [])
  ]);
}

function funnelCap(won) {
  if (won < 1e8) return won.toLocaleString("ko-KR") + "원";
  const eok = Math.round(won / 1e8);
  const jo = Math.floor(eok / 10000);
  const rest = eok % 10000;
  return [jo ? jo.toLocaleString("ko-KR") + "조" : "", rest ? rest.toLocaleString("ko-KR") + "억" : ""].filter(Boolean).join(" ") + " 원";
}
