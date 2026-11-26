import assert from "node:assert/strict";
import { test } from "node:test";
import { adjust, centeredBox, nextPanel, touchesStripBoundary } from "./panel-keyboard.mjs";

test("nudges each edge independently in image pixels", () => {
  const box = [20, 20, 60, 60];
  assert.deepEqual(adjust(box, 1, 0, "w", 100, 100), [21, 20, 60, 60]);
  assert.deepEqual(adjust(box, 0, -10, "n", 100, 100), [20, 10, 60, 60]);
  assert.deepEqual(adjust(box, -10, 0, "e", 100, 100), [20, 20, 50, 60]);
  assert.deepEqual(adjust(box, 0, 1, "s", 100, 100), [20, 20, 60, 61]);
});

test("nudges stop at strip boundaries and preserve a one-pixel minimum", () => {
  const box = [1, 1, 2, 2];
  assert.deepEqual(adjust(box, 10, 0, "w", 10, 10), box);
  assert.deepEqual(adjust(box, 0, -10, "n", 10, 10), [1, 0, 2, 2]);
  assert.deepEqual(adjust(box, -10, 0, "e", 10, 10), box);
  assert.deepEqual(adjust(box, 0, 10, "s", 10, 10), [1, 1, 2, 10]);
});

test("adds a centered box, clamped to the strip and valid on tiny strips", () => {
  assert.deepEqual(centeredBox(60, 400, 120, 800), [40, 380, 80, 420]);
  assert.deepEqual(centeredBox(140, 800, 120, 800), [80, 760, 120, 800]);
  assert.deepEqual(centeredBox(0, 0, 1, 1), [0, 0, 1, 1]);
});

test("next and previous wrap in reading order", () => {
  const rows = [{ id: 5 }, { id: 2 }, { id: 7 }];
  assert.equal(nextPanel(rows, null, 1), rows[0]);
  assert.equal(nextPanel(rows, null, -1), rows[2]);
  assert.equal(nextPanel(rows, 7, 1), rows[0]);
  assert.equal(nextPanel(rows, 5, -1), rows[2]);
  assert.equal(nextPanel([], null, 1), undefined);
});

test("navigation resumes beside a deleted box instead of restarting at the first", () => {
  const remaining = [{id:0},{id:2},{id:3}];
  assert.equal(nextPanel(remaining, null, 1, undefined, 0).id, 2);
  assert.equal(nextPanel(remaining, null, -1, undefined, 1).id, 0);
  assert.equal(nextPanel(remaining, null, 1, undefined, -1).id, 0);
});

test("uncertain navigation uses exact clipping boundaries and starts after the current box", () => {
  const rows = [
    { id: 1, box: [0, 1, 8, 2] },
    { id: 2, box: [1, 2, 9, 3] },
    { id: 3, box: [1, 3, 10, 4] },
    { id: 4, box: [1, 4, 9, 10] },
  ];
  const matches = ({ box }) => touchesStripBoundary(box, 10, 10);
  assert.equal(touchesStripBoundary([1, 0, 9, 9], 10, 10), true);
  assert.equal(nextPanel(rows, 2, 1, matches), rows[2]);
  assert.equal(nextPanel(rows, 3, 1, matches), rows[3]);
  assert.equal(nextPanel(rows, 4, 1, matches), rows[0]);
  assert.equal(nextPanel([rows[1]], null, 1, matches), undefined);
});
