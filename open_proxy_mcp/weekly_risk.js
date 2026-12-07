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
    const history = textNode("div", "", "risk-history");
    for (const obs of company.history) {
      const col = textNode("div");
      const track = textNode("div", "", "risk-track");
      if (obs.score != null) {
        const fill = textNode("i");
        fill.style.width = obs.score + "%";
        track.append(fill);
      }
      col.append(textNode("time", obs.week), track,
        textNode("span", point(obs.score) + (obs.basis_changed && obs.score != null ? " ¹" : "")));
      history.append(col);
    }
    entry.append(row, textNode("h3", "주별 점수"), history);
    if (company.history.some(obs => obs.basis_changed && obs.score != null))
      entry.append(textNode("small", "¹ 당시 평가 기준이 달랐습니다.", "muted"));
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
