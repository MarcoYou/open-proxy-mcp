const riskModes = [["weekly", "전체 주간"], ["actual", "실제 관측 주간"], ["formula", "현행 산식 주간"], ["monthly", "월별 보관 관측"]];
const riskLabels = {actual:"실제 관측", saved_observation:"보관 실측", then_saved_inputs:"당시 자료 재계산", current_inputs:"사후 자료 재계산", month_record:"실제 관측"};

function riskPoints(company, mode) {
  let points = company.history;
  if (mode === "monthly") points = company.monthly || [];
  if (mode === "actual") points = points.filter(p => !p.origin || p.origin === "actual" || p.origin === "saved_observation");
  if (mode === "formula") {
    const merged = new Map(points.filter(p => p.same_formula).map(p => [p.week,p]));
    for (const p of company.formula_replays || []) merged.set(p.week,p);
    points = Array.from(merged.values()).sort((a,b) => a.week.localeCompare(b.week));
  }
  return points;
}

function riskComparison(view) {
  const panel = document.createElement("details");
  panel.className = "risk-comparison";
  panel.open = Boolean(view.comparison);
  panel.append(textNode("summary", "기업별 점수 비교"));
  const choices = textNode("div", "", "risk-choices");
  const mode = document.createElement("select");
  mode.setAttribute("aria-label", "비교 기간과 관측 기준");
  for (const [key, label] of riskModes) mode.add(new Option(label, key));
  const inputs = view.companies.map((company, index) => {
    const label = document.createElement("label");
    const input = document.createElement("input");
    input.type = "checkbox";
    input.checked = panel.open || index < 3;
    label.append(input, company.name);
    choices.append(label);
    return input;
  });
  const scroll = textNode("div", "", "risk-grid-scroll");
  const note = textNode("p", "", "muted");
  function draw() {
    const selected = view.companies.filter((_, index) => inputs[index].checked);
    scroll.replaceChildren();
    note.textContent = "";
    if (!selected.length) {
      scroll.append(textNode("p", "비교할 회사를 선택하세요."));
      resize();
      return;
    }
    const table = document.createElement("table");
    table.setAttribute("aria-label", "기업별 주주행동 리스크 점수 비교");
    const header = table.createTHead().insertRow();
    for (const label of ["관측일", ...selected.map(company => company.name), "점수 기준"]) {
      const cell = textNode("th", label);
      cell.scope = "col";
      header.append(cell);
    }
    const histories = selected.map(company => new Map(riskPoints(company, mode.value).map(obs => [obs.week, obs])));
    const dates = [...new Set(histories.flatMap(series => [...series.keys()]))].sort().reverse();
    const body = table.createTBody();
    for (const day of dates) {
      const row = body.insertRow();
      const observations = histories.map(series => series.get(day));
      const reference = observations.find(Boolean);
      const date = textNode("th", reference.observed_on || day);
      date.scope = "row";
      row.append(date);
      for (const obs of observations) {
        row.insertCell().textContent = obs?.score == null ? "—" : obs.score.toFixed(1);
      }
      row.insertCell().textContent = (riskLabels[reference.origin] || riskLabels.actual) + (reference.basis_changed ? " ¹" : "");
    }
    scroll.append(table);
    note.textContent = "— 미관측 · ¹ 현재와 평가 기준이 다른 구간";
    resize();
  }
  choices.addEventListener("change", draw);
  mode.addEventListener("change", draw);
  panel.addEventListener("toggle", resize);
  panel.append(choices, mode, scroll, note);
  draw();
  return panel;
}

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
  if (view.companies.length && (view.comparison || view.companies.length > 1)) list.append(riskComparison(view));
  if (view.missing?.length) list.append(textNode("p", "조회되지 않은 회사 · " + view.missing.join(", "), "muted"));
  list.append(heading);
  const point = value => value == null ? "—" : value.toFixed(1);
  for (const company of view.companies) {
    const entry = document.createElement("details");
    const row = textNode("summary", "", "risk-cols");
    columns(row, [company.name, point(company.prior), point(company.score),
      company.delta == null ? "—" : (company.delta > 0 ? "+" : "") + point(company.delta)]);
    entry.append(row);
    entry.append(textNode("h3", "주별 점수"));
    const select = document.createElement("select");
    select.setAttribute("aria-label", company.name + " 이력 보기");
    for (const [key, label] of riskModes) select.add(new Option(label, key));
    const history = textNode("div", "", "risk-history");
    const note = textNode("p", "", "muted");
    function drawHistory() {
      const points = riskPoints(company, select.value);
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
          textNode("small", (riskLabels[obs.origin] || riskLabels.actual) + (obs.basis_changed ? " ¹" : "")));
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
  if (!view.companies.length && !view.missing?.length) list.append(textNode("p", view.company ? "이 회사의 관측을 찾지 못했습니다."
    : view.previous ? "전주 대비 상승한 기업이 없습니다." : "같은 기준으로 비교할 직전 주가 없습니다."));
  root.replaceChildren(title, textNode("p", period, "muted"), list, textNode("p", view.basis, "muted"),
    textNode("p", "Miller · 공개서한 등 홈페이지 자료 마지막 승인 " + (view.letters_checked || "미확인")
      + (view.letters_lag ? " · 이후 서한은 반영이 지연될 수 있습니다." : ""), "muted"));
  opmFigureCopy(root, title, ".risk-list", () => ["Miller"]);
  resize();
}

function renderAnnualGovernance(view) {
  const root = el("agenda");
  const title = textNode("h2", "최근 1년 거버넌스 이슈");
  const list = textNode("div", "", "risk-list annual-risk");
  const dates = textNode("p", view.start + " — " + view.end + " · 근거가 있는 " + view.total + "개사", "muted");
  for (const company of view.companies) {
    const entry = document.createElement("details");
    const summary = textNode("summary", "", "annual-company");
    const name = textNode("strong", company.name);
    const counts = textNode("span", company.count + "건");
    summary.append(name, counts);
    if (company.pair) {
      const change = company.pair.delta;
      summary.append(textNode("span", "전년 " + (change > 0 ? "+" : "") + change.toFixed(1) + "점"));
    }
    const types = textNode("small", company.kinds.join(" · "), "muted annual-types");
    summary.append(types);
    entry.append(summary);
    if (company.pair) {
      const pair = company.pair;
      entry.append(textNode("p", pair.prior_date + " " + pair.prior.toFixed(1) + "점 → " +
        view.score_date + " " + pair.score.toFixed(1) + "점", "muted"));
    }
    const events = document.createElement("ol");
    events.className = "annual-events";
    function draw(items) {
      events.replaceChildren();
      for (const event of items) {
        const row = document.createElement("li");
        row.append(textNode("time", event.date), textNode("strong", event.kind), textNode("p", event.detail));
        for (const ref of event.links) {
          if (!/^https?:\/\//i.test(ref.url)) continue;
          const a = textNode("a", ref.label.includes("DART") ? "공시 원문 ↗" : ref.label + " ↗");
          a.href = ref.url;
          a.target = "_blank";
          a.rel = "noopener noreferrer";
          useHostForLink(a);
          row.append(a, " ");
        }
        events.append(row);
      }
    }
    let loaded = false;
    entry.addEventListener("toggle", async () => {
      if (entry.open && !loaded) {
        loaded = true;
        draw(company.events);
        if (company.events.length < company.count) {
          const notice = textNode("p", "전체 공시를 불러오는 중입니다.", "muted");
          entry.append(notice);
          try {
            const args = {company: company.key, period: "year"};
            const res = bridgeTools ? await bridgeRequest("tools/call", {name: "screen_shareholder_risk", arguments: args})
              : await window.openai.callTool("screen_shareholder_risk", args);
            const data = (res?._meta || res?.toolResponseMetadata)?.["opm/annual-governance"] ||
              res?.structuredContent?.annual_governance || res?.annual_governance;
            const all = data?.companies?.find(c => c.key === company.key);
            if (!all || all.events.length < all.count) throw new Error();
            draw(all.events);
            notice.remove();
          } catch {
            notice.textContent = "현재 " + company.events.length + "건 표시 · 전체 공시를 다시 보려면 회사를 다시 펼쳐 주세요.";
            loaded = false;
            entry.addEventListener("toggle", () => notice.remove(), {once:true});
          }
        }
      }
      resize();
    });
    entry.append(events);
    list.append(entry);
  }
  if (view.missing?.length) list.append(textNode("p", "기간 내 연결된 공시 없음 · " + view.missing.join(", ")));
  const note = textNode("p", view.companies.some(c => c.pair) ? "전년과 같은 기준으로 관측된 회사만 점수 등락을 표시합니다."
    : "표시된 회사는 비교 가능한 전년 점수가 없어 공시 흐름으로 봅니다.", "muted");
  const coverage = [["주주활동",view.score_date], ["공개서한",view.letters_day], ["독립이사",view.directors_day],
    ["소송·최대주주 공시",view.ledger_day]].map(([label,day]) => label + " " + (day || "미확인")).join(" · ");
  root.replaceChildren(title, dates, note, list, textNode("p", coverage +
    (view.review ? " · 독립이사 공시 " + view.review + "건 원문 대조 필요" : ""), "muted"));
  opmFigureCopy(root, title, ".annual-risk", () => ["DART", "Miller"]);
  resize();
}
