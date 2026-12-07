// Native disclosure rows keep the score, its history and the source documents together.
function renderWeeklyRisk(view) {
  const root = el("agenda");
  const title = textNode("h2", "주주행동 리스크 · 주간 변화");
  const period = (view.stale ? "최근 확정 주 " : "") + view.week + " · " + view.count + "개사 관측";
  const list = textNode("div", "", "risk-list");
  function columns(row, cells) {
    cells.forEach(cell => row.append(textNode("span", cell)));
  }
  const heading = textNode("div", "", "risk-cols risk-head");
  columns(heading, ["회사", "전주", "이번 주", "변화"]);
  list.append(heading);
  const point = value => value == null ? "—" : value.toFixed(1);
  for (const company of view.companies) {
    const entry = document.createElement("details");
    const row = textNode("summary", "", "risk-cols");
    columns(row, [company.name, point(company.prior), point(company.score),
      company.delta == null ? "—" : (company.delta > 0 ? "+" : "") + point(company.delta)]);
    entry.append(row);
    entry.append(textNode("h3", "주별 점수"));
    const modes = [["weekly", "전체 주간"], ["actual", "실제 관측 주간"], ["formula", "현행 산식 주간"], ["monthly", "월별 보관 관측"]];
    const select = document.createElement("select");
    select.setAttribute("aria-label", company.name + " 이력 보기");
    for (const [key, label] of modes) select.add(new Option(label, key));
    const history = textNode("div", "", "risk-history");
    const note = textNode("p", "", "muted");
    const labels = {actual:"실제 관측", saved_observation:"보관 실측", then_saved_inputs:"당시 자료 재계산", current_inputs:"사후 자료 재계산", month_record:"실제 관측"};
    function drawHistory() {
      let points = company.history;
      if (select.value === "monthly") points = company.monthly || [];
      if (select.value === "actual") points = points.filter(p => !p.origin || p.origin === "actual" || p.origin === "saved_observation");
      if (select.value === "formula") {
        const merged = new Map(points.filter(p => p.same_formula).map(p => [p.week,p]));
        for (const p of company.formula_replays || []) merged.set(p.week,p);
        points = Array.from(merged.values()).sort((a,b) => a.week.localeCompare(b.week));
      }
      const rows = points.slice().reverse().map(obs => {
        const col = textNode("div");
        const track = textNode("div", "", "risk-track");
        if (obs.score != null) {
          const fill = textNode("i");
          fill.style.width = obs.score + "%";
          if (obs.origin === "then_saved_inputs" || obs.origin === "current_inputs") fill.className = "risk-replay";
          track.append(fill);
        }
        col.append(textNode("time", obs.observed_on || obs.week), track, textNode("span", point(obs.score)),
          textNode("small", (labels[obs.origin] || labels.actual) + (obs.basis_changed ? " ¹" : "")));
        return col;
      });
      history.replaceChildren(...rows);
      const notes = [];
      if (points.some(p => p.origin === "saved_observation")) notes.push("보관 실측은 주간 기록을 시작하기 전에 실제로 점수를 산출한 날짜입니다.");
      if (select.value === "monthly") notes.push("월별 보관 점수는 실제 관측일로 표시합니다.");
      if (points.some(p => p.origin === "current_inputs")) notes.push("사후 자료 재계산에는 당시 공개되지 않았던 정보가 포함될 수 있습니다.");
      if (points.some(p => p.basis_changed)) notes.push("¹ 현재와 평가 기준이 다른 구간입니다.");
      note.textContent = notes.join(" ");
      resize();
    }
    select.addEventListener("change", drawHistory);
    entry.append(select, history, note);
    drawHistory();
    entry.append(textNode("h3", "점수에 반영된 활동"));
    const events = document.createElement("ul");
    for (const event of company.evidence) {
      const li = textNode("li");
      li.append(textNode("strong", event.kind), " · ", textNode("time", event.date || "날짜 미확인"),
                textNode("p", event.detail));
      for (const ref of event.links) {
        if (!/^https?:\/\//i.test(ref.url)) continue;
        const a = textNode("a", ref.label === "DART 공시" ? "공시 원문 ↗" : ref.label + " ↗");
        a.href = ref.url; a.target = "_blank"; a.rel = "noopener noreferrer";
        useHostForLink(a); li.append(a, " ");
      }
      events.append(li);
    }
    if (events.childElementCount) entry.append(events);
    else entry.append(textNode("p", "이 관측에서 점수에 반영된 개별 근거가 없습니다.", "muted"));
    entry.open = Boolean(view.company);
    entry.addEventListener("toggle", resize);
    list.append(entry);
  }
  if (!view.companies.length) list.append(textNode("p", view.company ? "이 회사의 관측을 찾지 못했습니다."
    : view.previous ? "전주 대비 상승한 기업이 없습니다." : "같은 기준으로 비교할 직전 주가 없습니다."));
  root.replaceChildren(title, textNode("p", period, "muted"), list, textNode("p", view.basis, "muted"),
    textNode("p", "Miller · 공개서한 등 홈페이지 자료 마지막 승인 " + (view.letters_checked || "미확인")
      + (view.letters_lag ? " · 이후 서한은 반영이 지연될 수 있습니다." : ""), "muted"));
  opmFigureCopy(root, title, ".risk-list", () => ["Miller"]);
  resize();
}
