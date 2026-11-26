export function rowGutters(rows, { minRows = 8, flatRange = 20, rowStd = 8 } = {}) {
  const flat = rows.map(row => {
    if (!row.length) return false;
    let min = 255;
    let max = 0;
    let sum = 0;
    for (const value of row) {
      min = Math.min(min, value);
      max = Math.max(max, value);
      sum += value;
    }
    const mean = sum / row.length;
    let variance = 0;
    for (const value of row) variance += (value - mean) ** 2;
    return max - min <= flatRange && Math.sqrt(variance / row.length) <= rowStd;
  });
  const runs = [];
  for (let start = 0; start < flat.length;) {
    if (!flat[start]) { start += 1; continue; }
    let end = start + 1;
    while (end < flat.length && flat[end]) end += 1;
    if (end - start >= minRows) runs.push({ top: start, bottom: end });
    start = end;
  }
  return runs;
}

// Read one decoded tile at a time. The returned metadata is small and contains
// only row positions; the canvas and pixel buffer are released by the caller.
export function scanTileGutters(imageData, width, height, offsetY = 0, options) {
  const rows = [];
  const stride = 4;
  for (let y = 0; y < height; y += 1) {
    const row = [];
    for (let x = 0; x < width; x += stride) {
      const i = (y * width + x) * 4;
      row.push(Math.round(imageData[i] * 0.299 + imageData[i + 1] * 0.587 + imageData[i + 2] * 0.114));
    }
    rows.push(row);
  }
  return rowGutters(rows, options).map(run => ({ top: run.top + offsetY, bottom: run.bottom + offsetY }));
}

export function gutterBoundedGap(y, gutters, height) {
  const before = gutters.filter(run => run.bottom <= y).at(-1)?.bottom ?? 0;
  const after = gutters.find(run => run.top >= y)?.top ?? height;
  return after - before >= 2 ? [before, after] : null;
}

export function buildSnapLines({ gutters = [], frames = [], text = [], neighbors = [], candidates = [] }) {
  const lines = new Set();
  gutters.forEach(row => { lines.add(row.top); lines.add(row.bottom); });
  frames.forEach(line => lines.add(line.position));
  text.forEach(box => { lines.add(box[1]); lines.add(box[3]); });
  neighbors.forEach(box => { lines.add(box[1]); lines.add(box[3]); });
  candidates.forEach(box => { lines.add(box[1]); lines.add(box[3]); });
  return [...lines].filter(Number.isFinite).sort((a, b) => a - b);
}

export function jumpEdge(box, edge, direction, lines, min = 0, max = Infinity) {
  const index = ({ w: 0, n: 1, e: 2, s: 3 })[edge];
  if (index === undefined) return box;
  const current = box[index];
  const options = direction < 0
    ? lines.filter(value => value < current && value >= min)
    : lines.filter(value => value > current && value <= max);
  if (!options.length) return box;
  const next = direction < 0 ? options.at(-1) : options[0];
  const result = [...box];
  result[index] = next;
  if ((edge === "w" && next >= box[2]) || (edge === "e" && next <= box[0])
    || (edge === "n" && next >= box[3]) || (edge === "s" && next <= box[1])) return box;
  return result;
}

export function clickGrab(state, point, box, edge) {
  if (!state) return { phase: "grabbed", origin: point, box: [...box], edge };
  if (state.phase === "grabbed") return { phase: "idle", committed: true, box: state.preview ?? state.box };
  return { phase: "grabbed", origin: point, box: [...box], edge };
}

export function moveGrab(state, point, snap = [], disableSnap = false) {
  if (!state || state.phase !== "grabbed") return state;
  const dx = point.x - state.origin.x;
  const dy = point.y - state.origin.y;
  const index = ({ w: 0, n: 1, e: 2, s: 3 })[state.edge];
  if (index === undefined) return { ...state, preview: state.box.map((value, i) => value + (i % 2 ? dy : dx)) };
  let value = state.box[index] + (index % 2 ? dy : dx);
  if (!disableSnap) {
    const nearest = snap.length
      ? snap.reduce((best, candidate) => Math.abs(candidate - value) < Math.abs(best - value) ? candidate : best, snap[0])
      : value;
    if (Math.abs(nearest - value) <= 40) value = nearest;
  }
  const preview = [...state.box];
  preview[index] = value;
  return { ...state, preview };
}

export function serializeBoxes(rows) {
  return rows.map(row => row.box);
}
