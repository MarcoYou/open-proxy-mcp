// Connected stages of a product's supply chain. Each arrow opens its own evidence.
function renderSupplyChain(view) {
  const root = el("agenda");
  const edges = view.edges;
  const title = textNode("h2", view.focus + " 공급망");
  const controls = textNode("div", "", "switch chart-toolbar");
  const surface = textNode("div", "", "flow-surface");
  const detail = textNode("section", "", "flow-detail");
  detail.setAttribute("aria-live", "polite");
  const direction = textNode("p", "공급사 → 구매사 · 선을 누르면 품목과 원문이 열립니다.", "muted");
  const nodes = new Map();
  for (const edge of edges) {
    for (const name of [edge.supplier, edge.buyer]) {
      if (!nodes.has(name)) nodes.set(name, {name, depth:0, incoming:0, next:[]});
    }
    nodes.get(edge.supplier).next.push(nodes.get(edge.buyer));
    nodes.get(edge.buyer).incoming++;
  }
  const queue = [...nodes.values()].filter(n => !n.incoming);
  for (const node of queue) {
    for (const to of node.next) {
      to.depth = Math.max(to.depth,node.depth+1);
      if (!--to.incoming) queue.push(to);
    }
  }
  const layers = [];
  for (const n of nodes.values()) (layers[n.depth] ||= []).push(n);
  let selected = 0, tabular = false, lastWidth = 0;
  const diagramTab = button("관계도", () => { tabular=false; draw(); });
  const tableTab = button("표", () => { tabular=true; draw(); });
  controls.append(diagramTab, tableTab);
  root.replaceChildren(title, direction, controls, surface, detail);
  function choose(i) {
    selected = i;
    const e = edges[i];
    detail.replaceChildren(textNode("strong",e.supplier+" → "+e.buyer),
      textNode("p",e.item+" · "+e.stage,"flow-amount"),textNode("p",e.evidence));
    const source = contractSource(e.source);
    source.textContent = "원문 열기 ↗";
    detail.append(textNode("small",e.published+" · "),source);
    for (const g of surface.querySelectorAll("[data-edge]")) g.setAttribute("aria-pressed", String(+g.dataset.edge===i));
    resize();
  }
  function draw() {
    const width = lastWidth = Math.max(275,root.clientWidth);
    diagramTab.setAttribute("aria-pressed",String(!tabular));
    tableTab.setAttribute("aria-pressed",String(tabular));
    surface.replaceChildren();
    opmFigureCopy(root,title,".flow-map",()=>edges.map(e=>e.source)).hidden=tabular;
    if (tabular) {
      const table=textNode("table","");
      const head=table.createTHead().insertRow();
      for (const label of ["공급사","구매사","품목"]) head.append(textNode("th",label));
      const rows=table.createTBody();
      edges.forEach((e,i)=>{
        const row=rows.insertRow();
        row.insertCell().textContent=e.supplier;
        row.insertCell().textContent=e.buyer;
        const action=button(e.item,()=>choose(i));
        action.dataset.edge=i;
        row.insertCell().append(action);
      });
      surface.append(table);
      choose(selected);
      return;
    }
    const widest=Math.max(...layers.map(layer=>layer.length));
    // A wide fan of buyers reads as a column. Long international chains read top to bottom on phones.
    const vertical=width/layers.length<133 && widest<=3;
    const height=vertical ? layers.length*94-35 : Math.max(155,widest*57+14);
    const svg=svgElement("svg",{viewBox:"0 0 "+width+" "+height,width:"100%",height,role:"group",
      "aria-label":"공급사에서 구매사로 이어지는 공급망",class:"flow-map"});
    const defs=svgElement("defs",{});
    const marker=svgElement("marker",{id:"supply-end",viewBox:"0 0 10 10",refX:9,refY:5,markerWidth:8,markerHeight:8,orient:"auto",markerUnits:"userSpaceOnUse"});
    marker.append(svgElement("path",{d:"M0 0 L10 5 L0 10 Z",fill:"var(--accent)"}));
    defs.append(marker); svg.append(defs);
    const boxW=Math.min(148,vertical?width/widest-6:width/layers.length-28);
    const boxH=46;
    layers.forEach((layer,d)=>layer.forEach((node,idx)=>{
      node.x = vertical ? width*(idx+.5)/layer.length : boxW/2+2+d*(width-boxW-4)/Math.max(1,layers.length-1);
      node.y = vertical ? 25+d*94 : height*(idx+.5)/layer.length;
    }));
    const strokes=[];
    function nearestEdge(event, fallback) {
      if (!event.detail) return fallback;
      const point=new DOMPoint(event.clientX,event.clientY).matrixTransform(svg.getScreenCTM().inverse());
      let nearest=fallback, distance=Infinity;
      for (const [i,path] of strokes.entries()) {
        const length=path.getTotalLength();
        const steps=Math.ceil(length/3);
        for (let j=0;j<=steps;j++) {
          const p=path.getPointAtLength(length*j/steps);
          const d=Math.hypot(p.x-point.x,p.y-point.y);
          if (d<distance) { nearest=i; distance=d; }
        }
      }
      return nearest;
    }
    edges.forEach((e,i)=>{
      const a=nodes.get(e.supplier), b=nodes.get(e.buyer);
      const x=a.x+(vertical?0:boxW/2), y=a.y+(vertical?boxH/2:0);
      const tx=b.x-(vertical?0:boxW/2+1), ty=b.y-(vertical?boxH/2+1:0);
      const mx=(x+tx)/2,my=(y+ty)/2;
      const d=vertical ? `M${x} ${y} C${x} ${my} ${tx} ${my} ${tx} ${ty}` :
        `M${x} ${y} C${mx} ${y} ${mx} ${ty} ${tx} ${ty}`;
      const g=svgElement("g",{class:"flow-connection",role:"button",tabindex:0,"data-edge":i,
        "aria-label":e.supplier+" → "+e.buyer+" · "+e.item});
      const tip=svgElement("title",{}); tip.textContent=e.item+" · "+e.stage;
      g.append(tip,svgElement("path",{d,stroke:"var(--accent)",class:"flow-stroke","marker-end":"url(#supply-end)"}),
        svgElement("path",{d,class:"flow-hit"}));
      strokes.push(g.querySelector(".flow-stroke"));
      g.onclick=event=>choose(nearestEdge(event,i));
      g.onkeydown=ev=>{if (ev.key==="Enter" || ev.key===" ") {ev.preventDefault();choose(i);}};
      svg.append(g);
    });
    const ctx=document.createElement("canvas").getContext("2d");
    ctx.font="600 12px "+getComputedStyle(root).fontFamily;
    for (const n of nodes.values()) {
      const g=svgElement("g",{class:"flow-company"+(n.name===view.focus?" is-hub":""),transform:`translate(${n.x} ${n.y})`});
      const tip=svgElement("title",{}); tip.textContent=n.name;
      g.append(tip,svgElement("rect",{x:-boxW/2,y:-boxH/2,width:boxW,height:boxH,rx:5}));
      const lines=[""];
      for (const ch of n.name) {
        if (ctx.measureText(lines.at(-1)+ch).width>boxW-14) lines.push("");
        lines[lines.length-1]+=ch;
      }
      const region=view.regions?.[n.name];
      const label=svgElement("text",{"text-anchor":"middle"});
      lines.slice(0,2).forEach((line,i)=>{
        const span=svgElement("tspan",{x:0,y:(lines.length>1?-3:4)+14*i-(region?6:0),"font-size":12});
        span.textContent=(i===1&&lines.length>2?line.slice(0,-1)+"…":line).trim();
        label.append(span);
      });
      if (region) {
        const caption=svgElement("tspan",{x:0,y:(lines.length>1?18:13),"font-size":10,"font-weight":400});
        caption.textContent=region; label.append(caption);
      }
      g.append(label); svg.append(g);
    }
    surface.append(svg);
    choose(selected);
  }
  draw();
  const observer=new ResizeObserver(()=>{
    if (!surface.isConnected) observer.disconnect();
    else if (root.clientWidth>0 && Math.max(275,root.clientWidth)!==lastWidth) draw();
  });
  observer.observe(root);
}
