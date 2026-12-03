/* The opening animation: on the page's own background, light or dark, the mark is written the way the film writes
   it, one pen stroke from the tail to the end of the bar, the name is wiped in beside it, and the whole logo then
   flies to the sidebar's logo and becomes it. Once per window: a reload in the same tab goes straight to the app.
   A click or a key cuts it short. */
(function splash() {
  "use strict";
  const KEY = "freehand.splashed";
  try {
    if (sessionStorage.getItem(KEY)) return;
    sessionStorage.setItem(KEY, "1");
  } catch { /* storage refused: show it */ }
  // nobody wants to sit through it under automation or with reduced motion
  if (navigator.webdriver || matchMedia("(prefers-reduced-motion: reduce)").matches) return;

  const root = document.documentElement;
  const overlay = document.createElement("div");
  overlay.id = "splash";
  overlay.setAttribute("aria-hidden", "true");
  document.body.prepend(overlay);
  root.classList.add("splashing");

  let done = false;
  function finish() {
    if (done) return;
    done = true;
    overlay.remove();
    root.classList.remove("splashing");
  }
  setTimeout(finish, 9000);  // whatever goes wrong, the app is never left behind a blank screen

  const seg = (t, a, b) => Math.min(1, Math.max(0, (t - a) / (b - a)));
  const io3 = (k) => (k < .5 ? 4 * k * k * k : 1 - Math.pow(-2 * k + 2, 3) / 2);
  const out3 = (k) => 1 - Math.pow(1 - k, 3);
  const lerp = (a, b, k) => a + (b - a) * k;

  // milliseconds, after the film's 28.0 to 31.0 s, then the flight to the sidebar
  const T = { draw: [100, 1600], shift: [1300, 2600], word: [1700, 3000], move: [3300, 4150] };

  fetch("/splash.svg").then((r) => (r.ok ? r.text() : Promise.reject(new Error(r.status)))).then((src) => {
    overlay.innerHTML = src;
    const svg = overlay.querySelector("svg"), mark = svg.querySelector(".mark"), word = svg.querySelector(".word");
    const markPaths = [...mark.querySelectorAll("path")], wordPath = word.querySelector("path");
    const MARK_D = markPaths[0].getAttribute("d");
    // the name is uncovered from the left by a soft edge, as in the film
    const defs = svg.querySelector("defs");
    defs.insertAdjacentHTML("beforeend",
      '<linearGradient id="fh-splash-wipe" gradientUnits="userSpaceOnUse" y1="0" y2="0">' +
      '<stop offset="0" stop-color="#fff"/><stop offset="1" stop-color="#fff" stop-opacity="0"/></linearGradient>' +
      '<mask id="fh-splash-mask" maskUnits="userSpaceOnUse" x="150" y="-60" width="820" height="380">' +
      '<rect x="150" y="-60" width="820" height="380" fill="url(#fh-splash-wipe)"/></mask>');
    const wipe = defs.querySelector("#fh-splash-wipe");
    word.setAttribute("mask", "url(#fh-splash-mask)");

    const PEN = window.freehandPen(markPaths[0]);  // pen.js: the mark grows along its one pen stroke
    let penK = -1;
    function drawMark(k) {
      if (k === penK) return;
      penK = k;
      const d = k < 1 ? PEN.at(k) : MARK_D;
      for (const p of markPaths) p.setAttribute("d", d);
    }

    // While it is written the mark stands alone in the middle, larger; it then steps aside for the name.
    const box = mark.getBBox(), cx = box.x + box.width / 2, cy = box.y + box.height / 2;
    const vb = svg.viewBox.baseVal, DX = vb.x + vb.width / 2 - cx, DY = 23.8, GROW = 1.34;
    /* The name in the ink of the logo for the theme the page is in, the one the sidebar's logo has too, looked at every
       frame: the theme can be put on the page after the animation has begun (a page that came without it), and the
       background, a variable of the theme, changes with it at once. */
    const DARK = matchMedia("(prefers-color-scheme: dark)");
    let painted = "";
    function ink() {
      const theme = root.dataset.theme, dark = theme === "dark" || (theme !== "light" && DARK.matches);
      const c = dark ? "rgb(245,245,242)" : "rgb(11,11,12)";
      if (c === painted) return;
      painted = c;
      wordPath.setAttribute("fill", c);
      wordPath.setAttribute("stroke", c);
    }
    let flight = null;  // where the sidebar's logo is, measured once the flight starts

    function flightPlan() {
      const side = document.getElementById("side");
      const img = [...document.querySelectorAll("#side .logo img")].find((el) => el.offsetWidth > 0);
      const from = svg.getBoundingClientRect();
      if (!img || !side || side.getAttribute("aria-hidden") === "true") return { from, to: null };
      const to = img.getBoundingClientRect();
      const seen = to.width > 0 && to.right > 0 && to.left < innerWidth && to.bottom > 0 && to.top < innerHeight;
      return { from, to: seen ? to : null };
    }

    let start = performance.now();
    function frame(now) {
      if (done) return;
      const t = now - start;
      ink();
      drawMark(io3(seg(t, ...T.draw)));
      const sh = 1 - io3(seg(t, ...T.shift));
      mark.setAttribute("transform", `translate(${(DX * sh).toFixed(2)} ${(DY * sh).toFixed(2)}) ` +
        `translate(${cx} ${cy}) scale(${lerp(1, GROW, sh).toFixed(4)}) translate(${-cx} ${-cy})`);
      const kw = out3(seg(t, ...T.word));
      word.style.opacity = seg(t, T.word[0], T.word[0] + 400).toFixed(3);
      word.setAttribute("transform", `translate(${((1 - kw) * -23).toFixed(2)} 0)`);
      const edge = lerp(205, 935, kw);  // from just before the name to past its end, the soft edge 32 units wide
      wipe.setAttribute("x1", (edge - 32).toFixed(1));
      wipe.setAttribute("x2", edge.toFixed(1));

      if (t >= T.move[0]) {
        if (!flight) {
          flight = flightPlan();
          overlay.style.pointerEvents = "none";  // the app answers as soon as the logo leaves
        }
        const k = io3(seg(t, ...T.move)), { from, to } = flight;
        if (to) {
          const s = lerp(1, to.width / from.width, k);
          svg.style.transform = `translate(${lerp(0, to.left - from.left, k).toFixed(2)}px,` +
            `${lerp(0, to.top - from.top, k).toFixed(2)}px) scale(${s.toFixed(5)})`;
        } else {
          svg.style.opacity = (1 - k).toFixed(3);
          svg.style.transform = `scale(${lerp(1, .94, k).toFixed(4)})`;
        }
        const veil = (1 - out3(seg(t, T.move[0] + 50, T.move[1]))) * 100;
        overlay.style.backgroundColor = `color-mix(in srgb, var(--bg) ${veil.toFixed(1)}%, transparent)`;
        if (t >= T.move[1]) { finish(); return; }
      }
      requestAnimationFrame(frame);
    }
    // a click or a key skips to the flight, with the logo complete
    const skip = () => {
      const t = performance.now() - start;
      if (t < T.move[0]) start = performance.now() - T.move[0];
    };
    overlay.addEventListener("pointerdown", skip);
    addEventListener("keydown", skip, { once: true });
    start = performance.now();
    frame(start);  // the finished mark that was just parsed must not be painted even once
  }).catch(finish);
})();
