/* Capture the displayed figure locally. Both resources inline this file. */
(() => {
  const omit = ".figure-copy,.copy-feedback,.copy-preview,.flow-controls,.flow-detail,#chart-switch,#quarter-metric-label,#legacy-drawing .controls,#filing-sources,#notes,#source-differences,.portfolio-handoff,.issuer-actions,.export-xlsx,iframe";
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
    const {width,height} = svg.getBoundingClientRect();
    copy.setAttribute("width",width); copy.setAttribute("height",height);
    const image = new Image();
    image.width=Math.round(width); image.height=Math.round(height);
    image.src="data:image/svg+xml;charset=utf-8,"+encodeURIComponent(new XMLSerializer().serializeToString(copy));
    return image;
  }

  async function figurePng(figure) {
    const svgImages = [...figure.querySelectorAll("svg")].filter(svg => !svg.ownerSVGElement &&
      !svg.closest(omit) && svg.getBoundingClientRect().width).map(svgImage);
    const background = getComputedStyle(document.body).backgroundColor;
    const bounds = figure.getBoundingClientRect();
    let width = bounds.width;
    for (const box of figure.querySelectorAll(".chart-scroll,.flow-scroll,#chart-scroll,.portfolio-list")) {
      if (box.clientWidth) width=Math.max(width,bounds.width+box.scrollWidth-box.clientWidth);
    }
    const scale = Math.min(2,4096/Math.max(width,1),8192/Math.max(bounds.height,1));
    const canvas = await html2canvas(figure,{
      backgroundColor:background,scale,logging:false,imageTimeout:10000,
      ignoreElements: node => node.matches(omit),
      async onclone(doc,clone) {
        clone.style.width=Math.ceil(width)+"px";
        clone.style.maxWidth="none";
        for (const box of clone.querySelectorAll(".chart-scroll,.flow-scroll,#chart-scroll,.portfolio-list")) {
          box.style.maxHeight="none"; box.style.overflow="visible";
        }
        const graphics=[...clone.querySelectorAll("svg")].filter(svg=>!svg.ownerSVGElement && svg.getBoundingClientRect().width);
        await Promise.all(graphics.map(async (svg,i)=>{
          const img=svgImages[i];
          if (!img) return;
          await img.decode();
          const picture=doc.createElement("img");
          picture.src=img.src; picture.width=img.width; picture.height=img.height;
          picture.style.display="block";
          svg.replaceWith(picture);
        }));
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

  window.opmFigureCopy = (figure,head) => {
    const existing=head.querySelector(".figure-copy");
    if (existing) return existing;
    const button=element("button",null,"figure-copy"); button.type="button";
    button.setAttribute("aria-label","그림 복사"); button.title="그림 복사";
    button.innerHTML='<svg aria-hidden="true" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linejoin="round"><rect x="8" y="8" width="12" height="13" rx="2"/><path d="M15 8V5a2 2 0 0 0-2-2H5a2 2 0 0 0-2 2v10a2 2 0 0 0 2 2h3"/></svg>';
    const status=element("span",null,"copy-feedback"); status.setAttribute("role","status");
    head.classList.add("copy-heading"); head.append(button,status);
    let timer;
    button.onclick=async()=>{
      if (button.disabled) return;
      clearTimeout(timer);
      status.textContent=""; button.disabled=true;
      const png=figurePng(figure);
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
