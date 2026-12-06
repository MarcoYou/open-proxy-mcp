/* Capture the displayed figure locally. Both resources inline this file. */
(() => {
  const formats = new WeakMap();
  const excluded = ".figure-copy,.copy-feedback,.copy-preview";
  const svgStyle = ["fill","fill-opacity","fill-rule","stroke","stroke-opacity","stroke-width","stroke-dasharray","stroke-dashoffset","stroke-linecap","stroke-linejoin","opacity","color","font-family","font-size","font-weight","text-anchor","dominant-baseline","paint-order","marker-end","marker-start","stop-color","stop-opacity","visibility","display"];

  function svgImage(svg) {
    const copy = svg.cloneNode(true);
    const originals = [svg,...svg.querySelectorAll("*")];
    const clones = [copy,...copy.querySelectorAll("*")];
    for (const [i,node] of originals.entries()) {
      const style = getComputedStyle(node);
      for (const property of svgStyle) {
        const value = style.getPropertyValue(property).replace(/url\(["']?[^)#]*#([^)"']+)["']?\)/g,"url(#$1)");
        if (value) clones[i].style.setProperty(property,value);
      }
    }
    copy.querySelectorAll("#opm-view-title,#opm-view-note,#figure_1 > g[id^=text_]").forEach(node=>node.remove());
    const {width,height} = svg.getBoundingClientRect();
    let imageHeight=height;
    if (svg.id==="plot") {
      // Matplotlib places its heading and footnotes outside the axes. Crop that space too.
      const axes=[...svg.querySelectorAll('g[id^="axes_"]')].map(g=>g.getBoundingClientRect());
      if (axes.length && height) {
        const bounds=svg.getBoundingClientRect(), vb=svg.viewBox.baseVal;
        const y=Math.max(0,Math.min(...axes.map(r=>r.top))-bounds.top-4);
        const end=Math.min(height,Math.max(...axes.map(r=>r.bottom))-bounds.top+4);
        if (end>y) {
          imageHeight=end-y;
          copy.setAttribute("viewBox",[vb.x,vb.y+y*vb.height/height,vb.width,imageHeight*vb.height/height].join(" "));
        }
      }
    }
    copy.setAttribute("width",width); copy.setAttribute("height",imageHeight);
    const image = new Image();
    image.width=Math.round(width); image.height=Math.round(imageHeight);
    image.src="data:image/svg+xml;charset=utf-8,"+encodeURIComponent(new XMLSerializer().serializeToString(copy));
    return image;
  }

  function credit(value) {
    if (!value) return "";
    if (/^https?:\/\//i.test(value)) {
      try {
        const host = new URL(value).hostname.toLowerCase().replace(/^www\./,"");
        if (host === "sec.gov" || host.endsWith(".sec.gov")) return "SEC";
        if (host === "dart.fss.or.kr" || host === "opendart.fss.or.kr") return "DART";
        if (host === "kind.krx.co.kr") return "KIND";
        return host;
      } catch { return ""; }
    }
    if (/^SEC(?: EDGAR)?$/i.test(value)) return "SEC";
    return value;
  }

  function compactLegend(doc, legend) {
    const compact = doc.createElement("div");
    compact.className = "copy-keys";
    for (const item of legend.children) {
      const category = item.dataset.category;
      if (category === "all" || (!category && item.getAttribute("aria-pressed") === "false")) continue;
      const key = doc.createElement("span");
      const swatch = doc.createElement("i");
      if (category) {
        swatch.dataset.tone = {against:"negative",review:"review",clear:"positive",open:"neutral"}[category];
        swatch.className = "portion";
      } else {
        const color=doc.defaultView.getComputedStyle(item).getPropertyValue("--series-color").trim();
        swatch.style.backgroundColor=color;
        if (item.classList.contains("dashed")) {
          swatch.style.borderTop="3px dashed "+color;
          swatch.style.backgroundColor="transparent";
        } else if (legend.closest(".bars")) swatch.style.height="8px";
      }
      key.append(swatch,category ? item.textContent : item.getAttribute("aria-label"));
      compact.append(key);
    }
    return compact;
  }

  // html2canvas omits repeating gradients. Paint the same hatch as a small repeating tile.
  function paintHatches(root) {
    const style = getComputedStyle(root);
    for (const [selector,base,ink] of [[".voted","--stripe","--voted"],[".mark.band","--paper","--goal-fill"]]) {
      const marks=root.querySelectorAll(selector);
      if (!marks.length) continue;
      const tile=document.createElement("canvas"); tile.width=tile.height=10;
      const ctx=tile.getContext("2d");
      ctx.fillStyle=style.getPropertyValue(base).trim(); ctx.fillRect(0,0,10,10);
      ctx.strokeStyle=style.getPropertyValue(ink).trim(); ctx.lineWidth=4;
      ctx.beginPath();
      for (const x of [-10,0,10]) {ctx.moveTo(x-3,13); ctx.lineTo(x+13,-3);}
      ctx.stroke();
      const image="url("+tile.toDataURL()+")";
      for (const mark of marks) {
        mark.style.backgroundImage=image; mark.style.backgroundSize="10px 10px";
        mark.style.backgroundColor=style.getPropertyValue(base).trim();
      }
    }
  }

  async function figurePng(figure, format) {
    const candidates = [...figure.querySelectorAll(format.parts)];
    const parts = candidates.map((node,index)=>({node,index})).filter(({node})=>node.getBoundingClientRect().width);
    if (!parts.length) throw Error("No visible plot");
    // Snapshot SVG styles in the live theme before moving the drawing out of its widget.
    const graphics = node => node.matches("svg") ? [node] : [...node.querySelectorAll("svg")].filter(svg=>!svg.ownerSVGElement);
    const images = parts.map(({node})=>graphics(node).filter(svg=>!svg.closest(excluded) && svg.getBoundingClientRect().width).map(svgImage));
    const width = Math.ceil(Math.max(...parts.map(({node})=>Math.max(node.getBoundingClientRect().width,node.scrollWidth || 0))));
    const height = parts.reduce((sum,{node})=>sum+Math.max(node.scrollHeight || 0,node.getBoundingClientRect().height),0);
    const labels = [...new Set(format.sources().filter(Boolean).map(credit).filter(name=>name && name!=="OpenProxyAI"))];
    const attribution = "출처: "+[...(labels.length ? labels : ["원자료 미확인"]),"OpenProxyAI"].join(", ");
    const legacy = parts.find(({node})=>node.id==="plot");
    const background = getComputedStyle(legacy?.node || document.body).backgroundColor;
    const canvas = await html2canvas(figure,{
      backgroundColor:background,
      scale:Math.min(2,4096/(width+16),8192/(height+80)),logging:false,imageTimeout:10000,
      ignoreElements:node=>node.matches(excluded) || node.tagName==="IFRAME",
      async onclone(doc,clone) {
        const matches = [...clone.querySelectorAll(format.parts)];
        const content = doc.createDocumentFragment();
        if (format.unit) {
          const unit=doc.createElement("div"); unit.className="copy-unit"; unit.textContent=format.unit;
          content.append(unit);
        }
        for (const [i,{index}] of parts.entries()) {
          const part = matches[index];
          const originalSvgs = graphics(part).filter(svg=>svg.getBoundingClientRect().width);
          // html2canvas cannot reliably paint SVG markers, text and clip-paths itself.
          for (const [j,svg] of originalSvgs.entries()) {
            const img = images[i][j];
            await img.decode();
            const picture=doc.createElement("img");
            picture.src=img.src; picture.width=img.width; picture.height=img.height;
            picture.style.display=svg.parentElement===part && !svg.matches(".flow-map,.market-canvas,#plot") ? "inline-block" : "block";
            if (svg===part) content.append(picture);
            else svg.replaceWith(picture);
          }
          if (part.matches("svg")) continue;
          if (part.matches(".market-legend,.issue-filters")) content.append(compactLegend(doc,part));
          else {
            part.classList.remove("copy-heading");
            part.style.maxHeight="none"; part.style.overflow="visible"; part.style.margin="0";
            content.append(part);
          }
        }
        const foot=doc.createElement("div");
        foot.className="copy-credit"; foot.textContent=attribution;
        clone.replaceChildren(content,foot);
        clone.classList.add("copy-sheet");
        if (legacy) {
          clone.style.backgroundColor=background;
          foot.style.color="#52656a";
        }
        paintHatches(clone);
        Object.assign(clone.style,{display:"block",width:(width+16)+"px",maxWidth:"none",height:"auto",
          minHeight:"0",maxHeight:"none",padding:"8px",margin:"0",border:"0",borderRadius:"0",overflow:"visible",boxSizing:"border-box"});
      }
    });
    return new Promise((resolve,reject)=>canvas.toBlob(blob=>blob?.size ? resolve(blob) : reject(Error("PNG")), "image/png"));
  }

  function element(tag, text, className) {
    const node=document.createElement(tag);
    if (text) node.textContent=text;
    if (className) node.className=className;
    return node;
  }

  async function preview(figure,blob,label) {
    figure.querySelector(".copy-preview")?.remove();
    const box=element("div",null,"copy-preview");
    const msg=element("p","그림을 길게 누르거나 오른쪽 클릭해 복사하세요.");
    const img=element("img"); img.alt=label;
    const reader=new FileReader();
    const url=await new Promise((resolve,reject)=>{
      reader.onload=()=>resolve(reader.result); reader.onerror=reject; reader.readAsDataURL(blob);
    });
    img.src=url;
    const close=element("button","닫기"); close.type="button";
    close.onclick=()=>{box.remove();figure.querySelector(".figure-copy")?.focus();};
    box.append(msg,img,close);
    figure.append(box);
    close.focus();
  }

  window.opmFigureCopy = (figure,head,parts,sources,unit="") => {
    formats.set(head,{parts,sources,unit});
    const existing=head.querySelector(".figure-copy");
    if (existing) return existing;
    const button=element("button",null,"figure-copy"); button.type="button";
    button.setAttribute("aria-label","그림 복사"); button.title="그림 복사";
    button.innerHTML='<svg aria-hidden="true" width="16" height="16" viewBox="1.5 2 20 20" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linejoin="round"><rect x="8" y="8" width="12" height="13" rx="2"/><path d="M15 8V5a2 2 0 0 0-2-2H5a2 2 0 0 0-2 2v10a2 2 0 0 0 2 2h3"/></svg>';
    const status=element("span",null,"copy-feedback"); status.setAttribute("role","status");
    head.classList.add("copy-heading"); head.append(button,status);
    let timer;
    button.onclick=async()=>{
      if (button.disabled) return;
      clearTimeout(timer);
      status.textContent=""; button.disabled=true;
      const png=figurePng(figure,formats.get(head));
      try {
        // Pass the promise during the click, before Safari drops user activation.
        await navigator.clipboard.write([new ClipboardItem({"image/png":png})]);
        status.textContent="그림 복사됨";
      } catch {
        try {
          await preview(figure,await png,head.querySelector("h2")?.textContent || "공시 차트");
          status.textContent="직접 복사";
        } catch {status.textContent="그림을 만들지 못했습니다. 다시 시도하세요.";}
      } finally {
        button.disabled=false;
        timer=setTimeout(()=>{status.textContent="";},3200);
      }
    };
    return button;
  };
})();
