/* A filled outline written as one pen stroke, for the opening animation (splash.js) and the welcome page
   (welcome-motion.js). An outline that is one stroke runs out along one edge from the tail to the tip and back along
   the other; pairing the two edges point by point gives the stroke in order, so it can grow along itself.
   freehandPen(path) takes a path element holding one closed outline and returns { length, at(k) }: at(k) is the path
   data of the stroke written to the fraction k, with a round nib at its leading edge. */
(function pen() {
  "use strict";
  const made = new Map();  // the same outline drawn again (each new welcome page) is not worked out again

  /* The outline's points, *step* apart along it. Worked out here from the path data, which takes a few milliseconds:
     the browser's getPointAtLength, asked once per point, takes the better part of a second for the logo. Absolute
     M, L, Q, C and Z are what the drawings use; anything else is left to the browser. */
  function outline(d, step) {
    const tokens = d.match(/[A-Za-z]|-?(?:\d+\.?\d*|\.\d+)(?:e-?\d+)?/g) || [];
    const fine = [];  // the outline as short straight pieces
    let at = 0, cmd = "", x = 0, y = 0, x0 = 0, y0 = 0;
    const num = () => +tokens[at++];
    while (at < tokens.length) {
      if (/[A-Za-z]/.test(tokens[at])) cmd = tokens[at++];
      if (cmd === "M") {
        if (fine.length) return null;  // one outline only
        x = x0 = num(); y = y0 = num(); fine.push([x, y]); cmd = "L";
      } else if (cmd === "L") { x = num(); y = num(); fine.push([x, y]); }
      else if (cmd === "Q" || cmd === "C") {
        const c = cmd === "Q" ? [num(), num()] : [num(), num(), num(), num()], ex = num(), ey = num();
        const pts = [[x, y], ...(cmd === "Q" ? [c] : [[c[0], c[1]], [c[2], c[3]]]), [ex, ey]].map((q) => q.flat());
        for (let i = 1; i <= 16; i++) {  // de Casteljau, sixteen pieces a curve
          let q = pts.map((v) => v.slice());
          while (q.length > 1) q = q.slice(1).map((v, j) => [lerp(q[j][0], v[0], i / 16), lerp(q[j][1], v[1], i / 16)]);
          fine.push(q[0]);
        }
        x = ex; y = ey;
      } else if (cmd === "Z" || cmd === "z") { fine.push([x0, y0]); x = x0; y = y0; cmd = ""; }
      else return null;
    }
    if (fine.length < 3) return null;
    const lens = [0];
    for (let i = 1; i < fine.length; i++)
      lens.push(lens[i - 1] + Math.hypot(fine[i][0] - fine[i - 1][0], fine[i][1] - fine[i - 1][1]));
    const L = lens[lens.length - 1], N = Math.max(8, Math.ceil(L / step)), P = [];
    for (let i = 0, j = 1; i < N; i++) {
      const want = i * L / N;
      while (j < lens.length - 1 && lens[j] < want) j++;
      const k = (want - lens[j - 1]) / (lens[j] - lens[j - 1] || 1);
      P.push([lerp(fine[j - 1][0], fine[j][0], k), lerp(fine[j - 1][1], fine[j][1], k)]);
    }
    return P;
  }
  const lerp = (a, b, k) => a + (b - a) * k;
  function slowly(path, step) {
    const L = path.getTotalLength(), N = Math.max(8, Math.ceil(L / step)), P = [];
    for (let i = 0; i < N; i++) { const q = path.getPointAtLength(i * L / N); P.push([q.x, q.y]); }
    return P;
  }

  // the points of an outline, for whoever needs its size or its turn without a pen (null: ask the browser)
  window.freehandOutline = outline;

  window.freehandPen = function freehandPen(path, step = .5) {
    const whole = path.getAttribute("d"), key = step + " " + whole;
    if (made.has(key)) return made.get(key);
    const P = outline(whole, step) || slowly(path, step), N = P.length;
    let iS = 0, iE = 0;  // the two caps: the leftmost and the rightmost point of the outline
    P.forEach((q, i) => { if (q[0] < P[iS][0]) iS = i; if (q[0] > P[iE][0]) iE = i; });
    const A = [], B = [];
    for (let i = iS; ; i = (i + 1) % N) { A.push(P[i]); if (i === iE) break; }
    for (let i = iS; ; i = (i - 1 + N) % N) { B.push(P[i]); if (i === iE) break; }
    const n = A.length, m = B.length, D = new Float32Array(n * m);
    const dist = (i, j) => Math.hypot(A[i][0] - B[j][0], A[i][1] - B[j][1]);
    for (let i = 0; i < n; i++) for (let j = 0; j < m; j++) {  // the shortest rungs stay square to the stroke
      const best = !i && !j ? 0 : Math.min(i ? D[(i - 1) * m + j] : Infinity, j ? D[i * m + j - 1] : Infinity,
        i && j ? D[(i - 1) * m + j - 1] : Infinity);
      D[i * m + j] = dist(i, j) + best;
    }
    const steps = [];
    for (let i = n - 1, j = m - 1; ;) {
      steps.push([i, j]);
      if (!i && !j) break;
      const a = i ? D[(i - 1) * m + j] : Infinity, b = j ? D[i * m + j - 1] : Infinity;
      const c = i && j ? D[(i - 1) * m + j - 1] : Infinity;
      if (c <= a && c <= b) { i--; j--; } else if (a <= b) i--; else j--;
    }
    steps.reverse();
    const cum = [0];
    let turn = 0;
    for (let s = 1; s < steps.length; s++) {
      const [i0, j0] = steps[s - 1], [i1, j1] = steps[s];
      cum.push(cum[s - 1] + Math.hypot(A[i1][0] + B[j1][0] - A[i0][0] - B[j0][0],
        A[i1][1] + B[j1][1] - A[i0][1] - B[j0][1]) / 2);
      const q = [A[i0], A[i1], B[j1], B[j0]];
      for (let v = 0; v < 4; v++) turn += q[v][0] * q[(v + 1) % 4][1] - q[(v + 1) % 4][0] * q[v][1];
    }
    const f = (v) => v.toFixed(2), str = (q) => f(q[0]) + " " + f(q[1]);
    const sa = A.map(str), sbr = B.map(str).reverse(), sweep = turn > 0 ? 1 : 0, total = cum[cum.length - 1];
    function at(k) {
      if (k >= 1) return whole;
      if (k <= 0) return "";
      const target = k * total;
      let lo = 0, hi = cum.length - 1;
      while (lo < hi) { const mid = (lo + hi) >> 1; if (cum[mid] < target) lo = mid + 1; else hi = mid; }
      const [i, j] = steps[lo], r = (dist(i, j) / 2).toFixed(2);
      // the leading edge is a half circle from one edge to the other: a round nib
      return "M" + sa.slice(0, i + 1).join("L") + `A${r} ${r} 0 0 ${sweep} ` + sbr.slice(m - 1 - j).join("L") + "Z";
    }
    const made1 = { length: total, at };
    made.set(key, made1);
    return made1;
  };
})();
