/* The welcome page of a new session comes in as the app opens: the logo as the opening animation writes it (the mark
   in one pen stroke, larger and alone, then stepping aside for the name, wiped in from the left), then the lettering
   under it, wiped in the same way.
   The page's own images stay where they are and are only hidden while a drawing over them moves; it is taken away
   once done, so what is left is exactly the still page. */
(function welcomeMotion() {
  "use strict";
  const root = document.documentElement;
  const texts = new Map();
  const load = (url) => {
    if (!texts.has(url)) {
      texts.set(url, fetch(url).then((r) => (r.ok ? r.text() : Promise.reject(new Error(r.status)))));
      texts.get(url).catch(() => texts.delete(url));
    }
    return texts.get(url);
  };
  const seg = (t, a, b) => Math.min(1, Math.max(0, (t - a) / (b - a)));
  const io3 = (k) => (k < .5 ? 4 * k * k * k : 1 - Math.pow(-2 * k + 2, 3) / 2);
  const out3 = (k) => 1 - Math.pow(1 - k, 3);
  const lerp = (a, b, k) => a + (b - a) * k;
  // milliseconds: the opening animation's choreography, a little quicker, then the lettering
  const T = { draw: [80, 1300], shift: [1050, 2150], still: [1300, 1900], word: [1400, 2500], line: [2150, 3250] };
  let made = 0;
  /* When the animation that is playing began. The page is drawn again while it plays (a project chosen draws it at
     once and again when the project has loaded, to name it): the new page goes on from where the old one was, rather
     than going blank and starting over. */
  let playing = null;

  function overlay(src, holder) {
    const box = document.createElement("div");
    // the ids of the gradients and masks are the page's, not the file's: two drawings must not share them
    const tag = "fh-w" + (++made) + "-";
    box.innerHTML = src.replace(/fh-splash-/g, tag).replace(/id="sg"/g, `id="${tag}sg"`)
      .replace(/url\(#sg\)/g, `url(#${tag}sg)`);
    const svg = box.querySelector("svg");
    svg.removeAttribute("role");
    svg.setAttribute("aria-hidden", "true");
    svg.setAttribute("class", "welcome-motion");
    holder.append(svg);
    return { svg, tag };
  }

  // A soft edge running from the left uncovers *node*: what the opening animation does to the name.
  function wiper(svg, tag, node, x, width, from, to) {
    const defs = svg.querySelector("defs") || svg.insertBefore(document.createElementNS(svg.namespaceURI, "defs"),
      svg.firstChild);
    const y = svg.viewBox.baseVal.y - 60, height = svg.viewBox.baseVal.height + 120;
    defs.insertAdjacentHTML("beforeend",
      `<linearGradient id="${tag}wipe" gradientUnits="userSpaceOnUse" y1="0" y2="0">` +
      '<stop offset="0" stop-color="#fff"/><stop offset="1" stop-color="#fff" stop-opacity="0"/></linearGradient>' +
      `<mask id="${tag}mask" maskUnits="userSpaceOnUse" x="${x}" y="${y}" width="${width}" height="${height}">` +
      `<rect x="${x}" y="${y}" width="${width}" height="${height}" fill="url(#${tag}wipe)"/></mask>`);
    const wipe = svg.querySelector(`#${tag}wipe`);
    node.setAttribute("mask", `url(#${tag}mask)`);
    // *k* from 0 to 1: the edge goes from *from* to *to*; *soft* is its width, *slide* how far the node comes from
    return (k, fade, soft, slide) => {
      node.style.opacity = fade.toFixed(3);
      node.setAttribute("transform", `translate(${((1 - k) * -slide).toFixed(2)} 0)`);
      const edge = lerp(from, to, k);
      wipe.setAttribute("x1", (edge - soft).toFixed(1));
      wipe.setAttribute("x2", edge.toFixed(1));
    };
  }

  /* The mark is written exactly as the opening animation writes it: the film's outline growing along its pen stroke.
     That outline is thinner than the logo's own mark and lies wholly inside it; the logo's mark comes up over it
     while the logo steps aside, so the drawing ends as the page's image and nothing changes when the image takes its
     place. */
  function logo(svg, tag, logoMark) {
    const mark = svg.querySelector(".mark"), word = svg.querySelector(".word");
    const markPaths = [...mark.querySelectorAll("path")], wordPath = word.querySelector("path");
    const pen = window.freehandPen(markPaths[0]);
    const still = mark.cloneNode(true);
    for (const p of still.querySelectorAll("path")) p.setAttribute("d", logoMark);
    still.setAttribute("class", "mark-still");
    still.style.opacity = "0";
    mark.after(still);
    const name = wiper(svg, tag, word, 150, 820, 205, 935);  // the opening animation's own numbers
    const b = mark.getBBox(), cx = b.x + b.width / 2, cy = b.y + b.height / 2;
    const vb = svg.viewBox.baseVal, DX = vb.x + vb.width / 2 - cx, DY = 23.8, GROW = 1.34;
    const dark = matchMedia("(prefers-color-scheme: dark)");
    let penK = -1;
    return (t) => {
      const theme = root.dataset.theme, ink = theme === "dark" || (theme !== "light" && dark.matches)
        ? "rgb(245,245,242)" : "rgb(11,11,12)";
      wordPath.setAttribute("fill", ink);
      wordPath.setAttribute("stroke", ink);
      const k = io3(seg(t, ...T.draw));
      if (k !== penK) {
        penK = k;
        const d = pen.at(k);
        for (const p of markPaths) p.setAttribute("d", d);
      }
      still.style.opacity = io3(seg(t, ...T.still)).toFixed(3);
      const sh = 1 - io3(seg(t, ...T.shift));
      const move = `translate(${(DX * sh).toFixed(2)} ${(DY * sh).toFixed(2)}) ` +
        `translate(${cx} ${cy}) scale(${lerp(1, GROW, sh).toFixed(4)}) translate(${-cx} ${-cy})`;
      mark.setAttribute("transform", move);
      still.setAttribute("transform", move);
      name(out3(seg(t, ...T.word)), seg(t, T.word[0], T.word[0] + 350), 32, 23);
    };
  }

  // The lettering comes in as the name does, its soft edge and its slide in proportion to its size.
  function lettering(svg, tag) {
    const shape = svg.querySelector("path"), vb = svg.viewBox.baseVal, scale = vb.width / 904.75;
    const soft = 32 * scale * 1.6, line = wiper(svg, tag, shape, vb.x - 20, vb.width + soft + 40, vb.x,
      vb.x + vb.width + soft);
    return (t) => line(out3(seg(t, ...T.line)), seg(t, T.line[0], T.line[0] + 350), soft, 23 * scale);
  }

  // Returns whether it plays: never under automation or reduced motion, nor under the opening animation, which has
  // just written the logo itself.
  window.freehandWelcomeMotion = function freehandWelcomeMotion(box) {
    if (navigator.webdriver || matchMedia("(prefers-reduced-motion: reduce)").matches
      || root.classList.contains("splashing") || !window.freehandPen) return false;
    const brand = box.querySelector(".welcome-brand"), tagline = box.querySelector(".welcome-tagline");
    if (!brand) return false;
    const holders = [brand, tagline].filter(Boolean);
    for (const h of holders) h.classList.add("writing");
    let over = false;
    const settle = () => {
      if (over) return;
      over = true;
      for (const h of holders) {
        h.classList.remove("writing");
        h.querySelector(":scope > .welcome-motion")?.remove();
      }
    };
    const end = tagline ? T.line[1] : Math.max(T.word[1], T.still[1]);
    setTimeout(settle, end + 4000);  // whatever goes wrong, the page is never left without its logo
    Promise.all([load("/splash.svg"), load("/logo-on-light.svg"), tagline ? load("/welcome-tagline.svg") : null])
      .then(([logoSrc, stillSrc, lineSrc]) => {
        if (over || !box.isConnected) return settle();
        const logoMark = stillSrc.match(/<path[^>]* d="([^"]+)"/)[1];  // the first path of the logo is its mark
        const a = overlay(logoSrc, brand), steps = [logo(a.svg, a.tag, logoMark)];
        if (lineSrc) {
          const b = overlay(lineSrc, tagline);
          steps.push(lettering(b.svg, b.tag));
        }
        const now = performance.now();
        const start = playing !== null && now - playing < end ? playing : now;
        playing = start;
        const frame = (now) => {
          if (over) return;
          if (!box.isConnected) return settle();
          const t = now - start;
          for (const step of steps) step(t);
          if (t >= end) return settle();
          requestAnimationFrame(frame);
        };
        frame(now);  // the finished drawing that was just parsed must not be painted even once
      }).catch(settle);
    return true;
  };
})();
