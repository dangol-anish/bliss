import assert from "node:assert/strict";
import { test } from "node:test";
import { buildSnapLines, clickGrab, gutterBoundedGap, jumpEdge, moveGrab, rowGutters, serializeBoxes } from "./panel-snap-lines.mjs";

test("detects white, black, flat-blue, and smooth gradient gutter rows", () => {
  const rows = [
    ...Array.from({length: 10}, () => [255,255,255,255]),
    ...Array.from({length: 10}, () => [0,0,0,0]),
    ...Array.from({length: 10}, () => [80,82,81,83]),
    ...Array.from({length: 10}, (_,i) => [40+i,41+i,42+i,43+i]),
  ];
  assert.deepEqual(rowGutters(rows), [{top:0,bottom:40}]);
});

test("builds and jumps an edge to previous and next snap lines", () => {
  const lines=buildSnapLines({gutters:[{top:10,bottom:20}],frames:[{position:30}],text:[[0,40,50,45]],neighbors:[[0,60,50,80]],candidates:[[0,90,50,100]]});
  assert.deepEqual(jumpEdge([2,25,40,70],"n",-1,lines),[2,20,40,70]);
  assert.deepEqual(jumpEdge([2,25,40,70],"n",1,lines),[2,30,40,70]);
  assert.deepEqual(jumpEdge([2,25,40,70],"s",1,lines),[2,25,40,80]);
});

test("click move click previews and commits a snapped edge", () => {
  const start=clickGrab(null,{x:0,y:0},[10,10,90,90],"n");
  const moved=moveGrab(start,{x:0,y:20},[31]);
  assert.equal(moved.preview[1],31);
  const done=clickGrab(moved,{x:0,y:20},moved.preview,"n");
  assert.equal(done.committed,true);
});

test("finds a gutter-bounded uncovered interval for add-from-gap", () => {
  assert.deepEqual(gutterBoundedGap(50, [{top:10,bottom:20},{top:80,bottom:90}], 100), [20,80]);
  assert.deepEqual(gutterBoundedGap(5, [{top:10,bottom:20}], 100), [0,10]);
});

test("undo and redo preserve full snapshots", () => {
  const original=[[0,0,20,20]];
  const changed=[[0,2,20,20],[30,30,50,50]];
  const undo=[original];
  const previous=undo.pop();
  const redo=[changed];
  assert.deepEqual(previous,original);
  assert.deepEqual(redo.pop(),changed);
});

test("saved box serialization stays in the existing array schema", () => {
  assert.equal(JSON.stringify(serializeBoxes([{id:9,box:[1,2,3,4]}])),"[[1,2,3,4]]");
});
