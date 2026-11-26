export function clamp(value, min, max) {
  return Math.min(Math.max(value, min), max);
}

export function adjust(box, dx, dy, edge, width, height) {
  const [left, top, right, bottom] = box;
  if (edge === "move") {
    dx = clamp(dx, -left, width - right);
    dy = clamp(dy, -top, height - bottom);
    return [left + dx, top + dy, right + dx, bottom + dy];
  }
  return [
    edge.includes("w") ? clamp(left + dx, 0, right - 1) : left,
    edge.includes("n") ? clamp(top + dy, 0, bottom - 1) : top,
    edge.includes("e") ? clamp(right + dx, left + 1, width) : right,
    edge.includes("s") ? clamp(bottom + dy, top + 1, height) : bottom,
  ];
}

// The detector clips candidates to window and strip bounds. Only the
// outer strip bounds are available in a saved review.
export function touchesStripBoundary([left, top, right, bottom], width, height) {
  return left === 0 || top === 0 || right === width || bottom === height;
}

export function nextPanel(rows, selected, direction, matches = () => true, anchorIndex = null) {
  const index = rows.findIndex(row => row.id === selected);
  const start = index >= 0 ? index : anchorIndex ?? (direction < 0 ? 0 : -1);
  for (let step = 1; step <= rows.length; step++) {
    const row = rows[(start + step * direction + rows.length) % rows.length];
    if (matches(row)) return row;
  }
}

export function centeredBox(x, y, width, height) {
  const size = Math.min(width, height, Math.max(1, Math.round(width / 3)));
  const left = clamp(Math.round(x - size / 2), 0, width - size);
  const top = clamp(Math.round(y - size / 2), 0, height - size);
  return [left, top, left + size, top + size];
}
