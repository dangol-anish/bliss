import assert from "node:assert/strict";
import { test } from "node:test";
import { gutterBoundedGap, jumpEdge, rowGutters } from "./panel-snap-lines.mjs";

test("detects white, black, flat-blue, and smooth gradient gutter rows", () => {
  const rows = [
    ...Array.from({length: 10}, () => [255,255,255,255]),
    ...Array.from({length: 10}, () => [0,0,0,0]),
    ...Array.from({length: 10}, () => [80,82,81,83]),
    ...Array.from({length: 10}, (_,i) => [40+i,41+i,42+i,43+i]),
  ];
  assert.deepEqual(rowGutters(rows), [{top:0,bottom:40}]);
});

test("jumps an edge to previous and next snap lines", () => {
  const lines = [10, 20, 30, 40, 45, 60, 80, 90, 100];
  assert.deepEqual(jumpEdge([2,25,40,70],"n",-1,lines),[2,20,40,70]);
  assert.deepEqual(jumpEdge([2,25,40,70],"n",1,lines),[2,30,40,70]);
  assert.deepEqual(jumpEdge([2,25,40,70],"s",1,lines),[2,25,40,80]);
});

test("finds a gutter-bounded uncovered interval for add-from-gap", () => {
  assert.deepEqual(gutterBoundedGap(50, [{top:10,bottom:20},{top:80,bottom:90}], 100), [20,80]);
  assert.deepEqual(gutterBoundedGap(5, [{top:10,bottom:20}], 100), [0,10]);
});
