import { adjust, centeredBox, clamp, nextPanel, touchesStripBoundary } from "./panel-keyboard.mjs";
import { gutterBoundedGap, jumpEdge, scanTileGutters } from "./panel-snap-lines.mjs";
import { ChapterBatch } from "./chapter-batch.jsx";
import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { Button } from "./ui/button";
import { Label } from "./ui/label";
import { NativeSelect } from "./ui/native-select";
import { toast } from "./notifications";

const emptyBoxes = [];
const keyboardSetting = "bliss.panels.fastEdit";
const edgeLabels = { move: "Whole box", w: "Left edge", n: "Top edge", e: "Right edge", s: "Bottom edge" };
function cursorMode(edge) {
  if (edge === "n" || edge === "s") return "vertical";
  if (edge === "w" || edge === "e") return "horizontal";
  if (edge === "draw") return "draw";
  return "move";
}
function nearestDarkBoundary(start, size, isDark, radius = 48, minimumRun = 8) {
  if (!isDark(start)) return null;
  let left = start;
  let right = start;
  while (left > 0 && start - left < radius && isDark(left - 1)) left -= 1;
  while (right + 1 < size && right - start < radius && isDark(right + 1)) right += 1;
  if (right - left + 1 < minimumRun) return null;
  const edges = [];
  if (left > 0 && !isDark(left - 1)) edges.push(left);
  if (right + 1 < size && !isDark(right + 1)) edges.push(right + 1);
  return edges.length ? edges.reduce((best, edge) => Math.abs(edge - start) < Math.abs(best - start) ? edge : best) : null;
}
const shortcuts = [
  ["W", "Next box"],
  ["2", "Previous box"],
  ["Z", "Delete selected box"],
  ["X", "Next suspicious box"],
  ["G", "Next uncovered gap"],
  ["Arrows / Shift + arrows", "Move top, bottom, left, or right edge"],
  ["Alt / Cmd + arrows", "Move by 10 / 1 pixel"],
  ["A", "Add a starter box at viewport center"],
  ["Click empty space twice / N", "First click top-left, second bottom-right"],
  ["Double-click same empty point", "Add a gutter-bounded region"],
  ["Delete / Backspace", "Delete selected box (alternate)"],
  ["Ctrl or Cmd + Z", "Undo"],
  ["Ctrl or Cmd + Shift + Z / Ctrl + Y", "Redo"],
  ["Ctrl or Cmd + S", "Save current chapter"],
  ["? / Escape", "Open help / clear selection or close help"],
];
const zoomLevels = [0, 10, 20, 30, 40, 55, 70, 85, 100, 125];
const selectClass = "h-9 min-w-0 rounded-md border border-input bg-background pl-3 text-sm";
const handles = [
  ["nw", "-left-1.5 -top-1.5 cursor-nwse-resize"],
  ["n", "-top-1.5 left-1/2 -translate-x-1/2 cursor-ns-resize"],
  ["ne", "-right-1.5 -top-1.5 cursor-nesw-resize"],
  ["e", "-right-1.5 top-1/2 -translate-y-1/2 cursor-ew-resize"],
  ["se", "-bottom-1.5 -right-1.5 cursor-nwse-resize"],
  ["s", "-bottom-1.5 left-1/2 -translate-x-1/2 cursor-ns-resize"],
  ["sw", "-bottom-1.5 -left-1.5 cursor-nesw-resize"],
  ["w", "-left-1.5 top-1/2 -translate-y-1/2 cursor-ew-resize"],
];
const arrows = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] };

function readingOrder(a, b) {
  return a.box[1] - b.box[1] || a.box[0] - b.box[0];
}

async function request(path, options) {
  const response = await fetch(path, options);
  if (!response.ok) {
    const result = await response.json().catch(() => ({}));
    throw new Error(typeof result.detail === "string" ? result.detail : "Bliss could not finish that action.");
  }
  return response;
}

function send(path, payload, method = "POST") {
  return request(path, {
    method, headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload),
  });
}

export function Panels({ active }) {
  const [seriesList, setSeriesList] = useState(null);
  const [series, setSeries] = useState("");
  const [chapter, setChapter] = useState("");
  const [document, setDocument] = useState(null);
  const [boxes, setBoxes] = useState(emptyBoxes);
  const [saved, setSaved] = useState(emptyBoxes);
  const [undo, setUndo] = useState([]);
  const [redo, setRedo] = useState([]);
  const [keyboardEditing, setKeyboardEditing] = useState(() => localStorage.getItem(keyboardSetting) !== "false");
  const [keyboardEdge, setKeyboardEdge] = useState("move");
  const [pointerAction, setPointerAction] = useState("");
  const [drawMode, setDrawMode] = useState(false);
  const [drawAnchor, setDrawAnchor] = useState(null);
  const help = useRef(null);
  const requestedChapter = useRef(null);
  const notifiedSplitJob = useRef(null);
  const [selected, setSelected] = useState(null);
  const [selectedMany, setSelectedMany] = useState(() => new Set());
  const [reviewMode, setReviewMode] = useState(false);
  const [reviewed, setReviewed] = useState(() => new Set());
  const [gapCursor, setGapCursor] = useState(-1);
  const [chapterDrafts, setChapterDrafts] = useState(new Map());
  const [reload, setReload] = useState(0);
  const [pending, setPending] = useState("");
  const [progress, setProgress] = useState(0);
  const [splitProgress, setSplitProgress] = useState(null);
  const [zoomIndex, setZoomIndex] = useState(2);
  const [draft, setDraft] = useState(null);
  const [tileError, setTileError] = useState(false);
  const [gutters, setGutters] = useState([]);
  const drag = useRef(null);
  const keyboardHandler = useRef(null);
  const navigationAnchor = useRef(null);
  const tapGrab = useRef(null);
  const drawCorner = useRef(null);
  const ignoreDoubleClick = useRef(false);
  const nextBoxId = useRef(0);
  const canvas = useRef(null);
  const snapCanvas = useRef(null);
  const viewport = useRef(null);
  const zoomAnchor = useRef(null);
  const localEdits = useRef(false);
  const refreshPending = useRef(false);
  const zoom = zoomLevels[zoomIndex];
  const dirty = boxes !== saved;
  const query = new URLSearchParams({ series, chapter });
  const chapterKey = JSON.stringify([series, chapter]);
  const hasEdits = dirty || chapterDrafts.size > 0;
  const canEdit = document?.boxes != null;

  useLayoutEffect(() => {
    if (pointerAction) window.document.documentElement.dataset.panelsCursor = pointerAction;
    else delete window.document.documentElement.dataset.panelsCursor;
    return () => delete window.document.documentElement.dataset.panelsCursor;
  }, [pointerAction]);

  useEffect(() => {
    if (!active) return;
    const controller = new AbortController();
    request("/api/panels/series", { signal: controller.signal })
      .then(response => response.json())
      .then(setSeriesList)
      .catch(error => { if (!controller.signal.aborted) toast.error(error.message); });
    return () => controller.abort();
  }, [active]);

  useEffect(() => {
    if (!active) return;
    if (requestedChapter.current === null) {
      const params = new URLSearchParams(window.location.search);
      const requestedSeries = params.get("series");
      const requestedName = params.get("chapter");
      if (requestedSeries && requestedName) requestedChapter.current = [requestedSeries, requestedName];
    }
    if (!seriesList || !requestedChapter.current) return;
    const [requestedSeries, requestedName] = requestedChapter.current;
    const entry = seriesList.find(item => item.name === requestedSeries);
    if (!entry) return;
    requestedChapter.current = null;
    if (entry.chapters.includes(requestedName)) selectChapter(requestedSeries, requestedName);
  }, [active, seriesList]);

  useEffect(() => {
    if (!active) return;
    let cancelled = false;
    const id = localStorage.getItem("bliss.panels.splitJob");
    if (!id) return undefined;
    request(`/api/panels/split-progress/${id}`)
      .then(response => response.json())
      .then(job => {
        if (cancelled) return;
        setSplitProgress(job);
        if (job.status === "running") setPending("split");
        else localStorage.removeItem("bliss.panels.splitJob");
      })
      .catch(() => localStorage.removeItem("bliss.panels.splitJob"));
    return () => { cancelled = true; };
  }, [active]);

  useEffect(() => {
    if (!active || splitProgress?.status !== "running" || !splitProgress.id) return undefined;
    const controller = new AbortController();
    let timer;
    async function poll() {
      try {
        const response = await request(`/api/panels/split-progress/${splitProgress.id}`, { signal: controller.signal });
        const job = await response.json();
        if (controller.signal.aborted) return;
        setSplitProgress(job);
        if (job.status !== "running") {
          localStorage.removeItem("bliss.panels.splitJob");
          setPending(current => current === "split" ? "" : current);
          if (notifiedSplitJob.current === job.id) {
            if (job.status === "complete") toast.success(job.message);
            else toast.error("Panel edits were saved, but splitting failed", { description: job.error });
            notifiedSplitJob.current = null;
          }
        }
      } catch {
        // Keep polling; the split job continues in the local server.
      } finally {
        if (!controller.signal.aborted) timer = setTimeout(poll, 600);
      }
    }
    timer = setTimeout(poll, 350);
    return () => { controller.abort(); clearTimeout(timer); };
  }, [active, splitProgress?.id, splitProgress?.status]);

  useEffect(() => {
    function refresh(event) {
      if (event.detail !== "panels") return;
      if (drag.current || localEdits.current) {
        refreshPending.current = true;
        return;
      }
      setReload(value => value + 1);
    }
    window.addEventListener("bliss-batch-complete", refresh);
    return () => window.removeEventListener("bliss-batch-complete", refresh);
  }, []);

  useEffect(() => {
    if (!hasEdits && !drag.current && refreshPending.current) {
      refreshPending.current = false;
      setReload(value => value + 1);
    }
  }, [hasEdits]);

  useEffect(() => {
    if (!chapter) return;
    const cached = chapterDrafts.get(chapterKey);
    if (cached) {
      openReview(cached.document);
      nextBoxId.current = cached.nextId;
      setBoxes(cached.boxes);
      setSaved(cached.saved);
      setUndo(cached.undo);
      setRedo(cached.redo);
      return;
    }
    const controller = new AbortController();
    const params = new URLSearchParams({ series, chapter });
    request(`/api/panels/chapter?${params}`, { signal: controller.signal })
      .then(response => response.json())
      .then(result => { if (!controller.signal.aborted) openReview(result); })
      .catch(error => { if (!controller.signal.aborted) toast.error(error.message); });
    return () => controller.abort();
  }, [series, chapter, reload]);

  useEffect(() => {
    if (!hasEdits) return;
    function confirmClose(event) {
      event.preventDefault();
      event.returnValue = "";
    }
    window.addEventListener("beforeunload", confirmClose);
    return () => window.removeEventListener("beforeunload", confirmClose);
  }, [hasEdits]);

  useEffect(() => {
    if (!document?.width || !document?.height || !document?.tile_height) {
      setGutters([]);
      return;
    }
    const controller = new AbortController();
    setGutters([]);
    (async () => {
      const found = [];
      const surface = globalThis.document.createElement("canvas");
      const context = surface.getContext("2d", { willReadFrequently: true });
      if (!context || typeof createImageBitmap !== "function") return;
      for (let index = 0; index < Math.ceil(document.height / document.tile_height); index += 1) {
        const params = new URLSearchParams({ series, chapter, source: document.source });
        const response = await fetch(`/api/panels/tile/${index}?${params}`, { signal: controller.signal });
        if (!response.ok) continue;
        const bitmap = await createImageBitmap(await response.blob());
        surface.width = bitmap.width;
        surface.height = bitmap.height;
        context.drawImage(bitmap, 0, 0);
        const pixels = context.getImageData(0, 0, bitmap.width, bitmap.height).data;
        found.push(...scanTileGutters(pixels, bitmap.width, bitmap.height, index * document.tile_height));
        bitmap.close();
      }
      if (!controller.signal.aborted) {
        found.sort((a, b) => a.top - b.top);
        const merged = [];
        for (const run of found) {
          const previous = merged.at(-1);
          if (previous && run.top <= previous.bottom) previous.bottom = Math.max(previous.bottom, run.bottom);
          else merged.push({ ...run });
        }
        setGutters(merged);
      }
    })().catch(() => {});
    return () => controller.abort();
  }, [document, series, chapter, reload]);

  useLayoutEffect(() => {
    const anchor = zoomAnchor.current;
    zoomAnchor.current = null;
    if (!anchor || !canvas.current) return;
    const scroller = viewport.current;
    const view = scroller.getBoundingClientRect();
    const strip = canvas.current.getBoundingClientRect();
    scroller.scrollLeft += strip.left + anchor.x * strip.width - view.left - scroller.clientWidth / 2;
    scroller.scrollTop += strip.top + anchor.y * strip.height - view.top - anchor.offsetY;
  }, [zoom]);

  function changeZoom(direction) {
    const next = zoomIndex + direction;
    if (drag.current || next < 0 || next >= zoomLevels.length) return;
    const scroller = viewport.current;
    const view = scroller.getBoundingClientRect();
    const strip = canvas.current.getBoundingClientRect();
    const offsetY = scroller.scrollTop === 0 ? 0 : scroller.clientHeight / 2;
    zoomAnchor.current = {
      x: strip.width ? clamp((view.left + scroller.clientWidth / 2 - strip.left) / strip.width, 0, 1) : 0.5,
      y: strip.height ? clamp((view.top + offsetY - strip.top) / strip.height, 0, 1) : 0,
      offsetY,
    };
    setZoomIndex(next);
  }

  function openReview(result) {
    const records = (result?.boxes ?? []).map((box, index) => ({ id: index, box }));
    nextBoxId.current = records.length;
    setDocument(result);
    setBoxes(records);
    setSaved(records);
    setUndo([]);
    setRedo([]);
    setKeyboardEdge("move");
    setSelected(records[0]?.id ?? null);
    navigationAnchor.current = null;
    setSelectedMany(new Set());
    setReviewed(new Set());
    setGapCursor(-1);
    setTileError(false);
  }

  function selectChapter(nextSeries, nextChapter) {
    if (series === nextSeries && chapter === nextChapter) return;
    const nextId = nextBoxId.current;
    setChapterDrafts(current => {
      const drafts = new Map(current);
      if (dirty) drafts.set(chapterKey, { document, boxes, saved, undo, redo, nextId });
      else drafts.delete(chapterKey);
      localEdits.current = drafts.size > 0;
      return drafts;
    });
    openReview(null);
    drawCorner.current = null;
    setDrawAnchor(null);
    setDrawMode(false);
    setSeries(nextSeries);
    setChapter(nextChapter);
    viewport.current?.scrollTo(0, 0);
  }

  async function detect() {
    const progressId = crypto.randomUUID();
    const controller = new AbortController();
    let timer;
    setPending("detect");
    setProgress(0);
    async function poll() {
      try {
        const response = await request(`/api/panels/progress/${progressId}`, { signal: controller.signal });
        const { percent } = await response.json();
        if (!controller.signal.aborted && percent !== null) setProgress(percent);
      } catch {
        // The detection request reports failures.
      } finally {
        if (!controller.signal.aborted) timer = setTimeout(poll, 750);
      }
    }
    timer = setTimeout(poll, 400);
    try {
      const response = await send("/api/panels/detect", { series, chapter, source: document.source, progress_id: progressId });
      openReview(await response.json());
    } catch (error) {
      toast.error("Detection failed", { description: error.message });
    } finally {
      controller.abort();
      clearTimeout(timer);
      setPending("");
    }
  }

  async function save(all = false) {
    const edits = all ? new Map(chapterDrafts) : new Map();
    if (dirty) edits.set(chapterKey, { document, boxes });
    else edits.delete(chapterKey);
    setPending("save");
    let count = 0;
    let splitStarted = false;
    const failures = [];
    try {
      for (const [key, edit] of edits) {
        const [editSeries, editChapter] = JSON.parse(key);
        try {
          const payload = {
            series: editSeries, chapter: editChapter,
            source: edit.document.source, boxes: edit.boxes.map(row => row.box),
          };
          if (!all && key === chapterKey) {
            const response = await send("/api/panels/chapter/save-and-split", {
              ...payload, minimum: 1200, maximum: 3000,
            }, "PUT");
            const job = await response.json();
            localStorage.setItem("bliss.panels.splitJob", job.id);
            notifiedSplitJob.current = job.id;
            setSplitProgress(job);
            setPending("split");
            splitStarted = true;
          } else {
            await send("/api/panels/chapter", payload, "PUT");
          }
          if (key === chapterKey) setSaved(edit.boxes);
          setChapterDrafts(current => {
            const remaining = new Map(current);
            remaining.delete(key);
            return remaining;
          });
          count++;
        } catch (error) {
          failures.push(`${editSeries} · ${editChapter}: ${error.message}`);
        }
      }
      if (count) toast.success(all ? `Saved panel edits for ${count} chapter${count === 1 ? "" : "s"}`
        : splitStarted ? "Panel edits saved; split images are running in the background" : "Panel edits saved");
      if (failures.length) toast.error("Some panel edits could not be saved", { description: failures.join(" · ") });
      if (!failures.length) localEdits.current = !all && chapterDrafts.size > 0;
    } finally {
      if (!splitStarted) setPending("");
    }
  }

  function apply(next) {
    localEdits.current = true;
    setUndo(history => [...history, boxes]);
    setRedo([]);
    setBoxes(next.sort(readingOrder));
  }

  function flushPanelRefresh() {
    if (!refreshPending.current || drag.current || localEdits.current) return;
    refreshPending.current = false;
    setReload(value => value + 1);
  }

  function undoEdit() {
    if (!undo.length) return;
    const previous = undo.at(-1);
    const stillPresent = previous.some(row => row.id === selected);
    localEdits.current = previous !== saved || chapterDrafts.size > 0;
    setBoxes(previous);
    setUndo(undo.slice(0, -1));
    if (keyboardEditing) setRedo(history => [...history, boxes]);
    setSelected(stillPresent ? selected : (previous[0]?.id ?? null));
    flushPanelRefresh();
  }

  function redoEdit() {
    if (!redo.length) return;
    const next = redo.at(-1);
    const stillPresent = next.some(row => row.id === selected);
    localEdits.current = next !== saved || chapterDrafts.size > 0;
    setUndo(history => [...history, boxes]);
    setRedo(redo.slice(0, -1));
    setBoxes(next);
    setSelected(stillPresent ? selected : (next[0]?.id ?? null));
    flushPanelRefresh();
  }

  function reveal(row) {
    setSelected(row.id);
    viewport.current.focus({ preventScroll: true });
    canvas.current.querySelector(`[data-panel-id="${row.id}"]`)
      ?.scrollIntoView({ block: "center", inline: "nearest" });
  }

  function navigate(direction, uncertain = false) {
    const overlaps = row => boxes.some(other => other.id !== row.id
      && Math.max(0, Math.min(row.box[2], other.box[2]) - Math.max(row.box[0], other.box[0]))
        * Math.max(0, Math.min(row.box[3], other.box[3]) - Math.max(row.box[1], other.box[1])) > 0);
    const matches = uncertain || reviewMode
      ? row => touchesStripBoundary(row.box, document.width, document.height) || overlaps(row)
      : undefined;
    const deletedAt = navigationAnchor.current;
    const startIndex = deletedAt === null ? null : direction > 0 ? deletedAt - 1 : deletedAt;
    const row = nextPanel(boxes, selected, direction, matches, startIndex);
    if (row) {
      reveal(row);
      navigationAnchor.current = null;
      if (reviewMode) setReviewed(old => new Set(old).add(row.id));
    }
    else if (uncertain) toast.info("No boxes touch a strip boundary.");
  }

  function navigateGap() {
    const gaps = [];
    for (let i = 0; i + 1 < gutters.length; i += 1) {
      const top = gutters[i].bottom;
      const bottom = gutters[i + 1].top;
      if (bottom - top > 1 && !boxes.some(row => row.box[1] <= (top + bottom) / 2 && row.box[3] >= (top + bottom) / 2)) gaps.push({ top, bottom });
    }
    if (!gaps.length) { toast.info("No gutter-bounded uncovered region found."); return; }
    const next = (gapCursor + 1) % gaps.length;
    setGapCursor(next);
    const rect = canvas.current.getBoundingClientRect();
    const y = gaps[next].top + (gaps[next].bottom - gaps[next].top) / 2;
    viewport.current.scrollTop += rect.top + y * rect.width / document.width - viewport.current.getBoundingClientRect().top - viewport.current.clientHeight / 2;
  }

  function addCentered() {
    const scroller = viewport.current;
    const view = scroller.getBoundingClientRect();
    const strip = canvas.current.getBoundingClientRect();
    if (!strip.width || !strip.height) return;
    const x = (view.left + scroller.clientWidth / 2 - strip.left) * document.width / strip.width;
    const y = (view.top + scroller.clientHeight / 2 - strip.top) * document.height / strip.height;
    const box = centeredBox(x, y, document.width, document.height);
    const id = nextBoxId.current++;
    apply([...boxes, { id, box }]);
    setSelected(id);
    viewport.current.focus({ preventScroll: true });
  }

  function pointInArtwork(event, snapBlack = true) {
    const rect = canvas.current.getBoundingClientRect();
    const scale = document.width / rect.width;
    const point = {
      x: clamp(Math.round((event.clientX - rect.left) * scale), 0, document.width),
      y: clamp(Math.round((event.clientY - rect.top) * scale), 0, document.height),
    };
    if (!snapBlack) return point;
    const tileIndex = Math.floor(point.y / document.tile_height);
    const tile = canvas.current.querySelector(`[data-strip-tile="${tileIndex}"]`);
    if (!tile?.complete || !tile.naturalWidth || !tile.naturalHeight) return { ...point, snapped: false };
    try {
      if (!snapCanvas.current) snapCanvas.current = globalThis.document.createElement("canvas");
      const sampleCanvas = snapCanvas.current;
      sampleCanvas.width = tile.naturalWidth;
      sampleCanvas.height = tile.naturalHeight;
      const context = sampleCanvas.getContext("2d", { willReadFrequently: true });
      context.drawImage(tile, 0, 0);
      const pixels = context.getImageData(0, 0, tile.naturalWidth, tile.naturalHeight).data;
      const tileTop = tileIndex * document.tile_height;
      const tileHeight = Math.min(document.tile_height, document.height - tileTop);
      const localX = clamp(Math.round(point.x * tile.naturalWidth / document.width), 0, tile.naturalWidth - 1);
      const localY = clamp(Math.round((point.y - tileTop) * tile.naturalHeight / tileHeight), 0, tile.naturalHeight - 1);
      const snapRadius = clamp(Math.round(48 * 100 / zoom), 48, 640);
      const minimumRun = clamp(Math.round(8 * 100 / zoom), 8, 100);
      const darkPixel = index => {
        const red = pixels[index];
        const green = pixels[index + 1];
        const blue = pixels[index + 2];
        const light = .299 * red + .587 * green + .114 * blue;
        return light <= 58 && Math.max(red, green, blue) - Math.min(red, green, blue) <= 48;
      };
      const rowEdge = nearestDarkBoundary(localX, tile.naturalWidth,
        x => darkPixel((localY * tile.naturalWidth + x) * 4), snapRadius, minimumRun);
      const columnEdge = nearestDarkBoundary(localY, tile.naturalHeight,
        y => darkPixel((y * tile.naturalWidth + localX) * 4), snapRadius, minimumRun);
      const x = rowEdge === null ? point.x : Math.round(rowEdge * document.width / tile.naturalWidth);
      const y = columnEdge === null ? point.y : tileTop + Math.round(columnEdge * tileHeight / tile.naturalHeight);
      return { x, y, snapped: x !== point.x || y !== point.y };
    } catch {
      return { ...point, snapped: false };
    }
  }

  function addFromGap(event) {
    if (ignoreDoubleClick.current) {
      ignoreDoubleClick.current = false;
      return;
    }
    if (!keyboardEditing || !canEdit || pending) return;
    const point = pointInArtwork(event, false);
    if (boxes.some(row => point.x >= row.box[0] && point.x <= row.box[2] && point.y >= row.box[1] && point.y <= row.box[3])) return;
    const gap = gutterBoundedGap(point.y, gutters, document.height);
    if (!gap) return;
    const [before, after] = gap;
    const id = nextBoxId.current++;
    apply([...boxes, { id, box: [0, before, document.width, after] }]);
    setSelected(id);
    event.preventDefault();
  }

  function keyboardShortcut(event) {
    const key = event.key.toLowerCase();
    if (event.altKey) return false;
    const hasCommand = event.metaKey || event.ctrlKey;
    if (hasCommand && key === "s") {
      event.preventDefault();
      if (!pending && !drag.current && dirty && !event.repeat) save();
      return true;
    }
    if (pending || drag.current) return false;
    if (hasCommand) {
      if (!((key === "z" && event.shiftKey) || (key === "y" && !event.shiftKey && event.ctrlKey))) return false;
      redoEdit();
      viewport.current.focus({ preventScroll: true });
    } else if (key === "?" && !event.repeat) {
      help.current?.showModal();
    } else if (key === "w") navigate(1);
    else if (key === "2") navigate(-1);
    else if (key === "z") {
      event.preventDefault();
      if (!event.repeat) remove();
    }
    else if (key === "f") stepChapter(1);
    else if (key === "e") stepChapter(-1);
    else if (key === "x") navigate(1, true);
    else if (key === "g") navigateGap();
    else if (key === "a") {
      if (!event.repeat) addCentered();
    } else if (key === "n" && !event.repeat) {
      drawCorner.current = null;
      setDrawAnchor(null);
      setDrawMode(true);
      toast.info("Draw a box with two clicks: first corner, then opposite corner.");
    } else return false;
    event.preventDefault();
    return true;
  }

  function remove() {
    if (selected === null && !selectedMany.size) return;
    if (selectedMany.size) {
      const removed = selectedMany;
      const indexes = boxes.flatMap((row, index) => removed.has(row.id) ? [index] : []);
      const index = indexes.length ? Math.min(...indexes) : 0;
      const remaining = boxes.filter(row => !removed.has(row.id));
      apply(remaining);
      setSelectedMany(new Set());
      setSelected(null);
      navigationAnchor.current = index;
      viewport.current.focus({ preventScroll: true });
      return;
    }
    const deletedIndex = boxes.findIndex(row => row.id === selected);
    const remaining = boxes.filter(row => row.id !== selected);
    apply(remaining);
    setSelected(null);
    navigationAnchor.current = deletedIndex;
    viewport.current.focus({ preventScroll: true });
  }

  function replaceBox(id, box) {
    apply(boxes.map(row => row.id === id ? { id, box } : row));
  }

  function begin(event, row, edge) {
    if (event.button !== 0 || pending || drag.current) return;
    event.stopPropagation();
    if (event.shiftKey && row) {
      setSelectedMany(old => new Set(old).add(row.id));
      setSelected(row.id);
      return;
    }
    if (row) navigationAnchor.current = null;
    if (row && !event.shiftKey) setSelectedMany(new Set());
    setSelected(row?.id ?? null);
    if (keyboardEditing && row) {
      event.preventDefault();
      if (tapGrab.current) {
        const edit = tapGrab.current;
        tapGrab.current = null;
        setPointerAction("");
        setDraft(null);
        if (edit.box.some((value, i) => value !== edit.original[i])) replaceBox(edit.id, edit.box);
        return;
      }
      const rect = canvas.current.getBoundingClientRect();
      const scale = document.width / rect.width;
      const x = (event.clientX - rect.left) * scale;
      const y = (event.clientY - rect.top) * scale;
      const [left, top, right, bottom] = row.box;
      const distances = [
        [Math.abs(x - left), "w"], [Math.abs(y - top), "n"],
        [Math.abs(x - right), "e"], [Math.abs(y - bottom), "s"],
      ].sort((a, b) => a[0] - b[0]);
      const activeEdge = edge !== "move" ? edge : distances[0][0] <= 16 ? distances[0][1] : null;
      if (!activeEdge) return;
      tapGrab.current = { id: row.id, original: row.box, box: row.box, edge: activeEdge, x, y };
      setPointerAction(cursorMode(activeEdge));
      viewport.current.focus({ preventScroll: true });
      return;
    }
    const rect = canvas.current.getBoundingClientRect();
    drag.current = {
      id: row?.id ?? null, original: row?.box, box: row?.box, edge,
      pointerId: event.pointerId,
      x: event.clientX - rect.left, y: event.clientY - rect.top, moved: false, frame: 0,
    };
    setPointerAction(cursorMode(edge));
    // Capture on the stable canvas. Resize handles move with the preview box;
    // capturing on a moving handle can lose the pointer before pointerup.
    canvas.current.setPointerCapture(event.pointerId);
  }

  function beginDrawing(event) {
    if (!canEdit || event.button !== 0 || pending || drag.current) return;
    if (!event.shiftKey && event.target.closest("button")) return;
    event.preventDefault();
    viewport.current.focus({ preventScroll: true });
    if (keyboardEditing && !event.shiftKey) {
      const point = pointInArtwork(event);
      if (!drawCorner.current) {
        drawCorner.current = point;
        setPointerAction("draw");
        setDrawAnchor(point);
        return;
      }
      const first = drawCorner.current;
      drawCorner.current = null;
      setPointerAction("");
      setDrawAnchor(null);
      setDrawMode(false);
      if (event.detail > 1 && Math.abs(first.x - point.x) <= 8 && Math.abs(first.y - point.y) <= 8) {
        ignoreDoubleClick.current = false;
        addFromGap(event);
        ignoreDoubleClick.current = true;
        return;
      }
      const id = nextBoxId.current++;
      apply([...boxes, { id, box: [Math.min(first.x, point.x), Math.min(first.y, point.y), Math.max(first.x, point.x), Math.max(first.y, point.y)] }]);
      setSelected(id);
      ignoreDoubleClick.current = event.detail > 1;
      return;
    }
    begin(event, null, "draw");
  }

  function boxStyle([left, top, right, bottom]) {
    return {
      left: `${left / document.width * 100}%`, top: `${top / document.height * 100}%`,
      width: `${(right - left) / document.width * 100}%`, height: `${(bottom - top) / document.height * 100}%`,
    };
  }

  function updateDrag(edit, clientX, clientY) {
    const rect = canvas.current.getBoundingClientRect();
    const dx = clientX - rect.left - edit.x;
    const dy = clientY - rect.top - edit.y;
    if (!edit.moved && Math.hypot(dx, dy) < 3) return;
    edit.moved = true;
    const scale = document.width / rect.width;
    if (edit.edge === "draw") {
      const x1 = clamp(Math.round(edit.x * scale), 0, document.width);
      const y1 = clamp(Math.round(edit.y * scale), 0, document.height);
      const x2 = clamp(Math.round((edit.x + dx) * scale), 0, document.width);
      const y2 = clamp(Math.round((edit.y + dy) * scale), 0, document.height);
      edit.box = [Math.min(x1, x2), Math.min(y1, y2), Math.max(x1, x2), Math.max(y1, y2)];
    } else {
      edit.box = adjust(edit.original, Math.round(dx * scale), Math.round(dy * scale),
        edit.edge, document.width, document.height);
    }
    setDraft({ id: edit.id, box: edit.box });
  }

  function move(event) {
    if (tapGrab.current) {
      const edit = tapGrab.current;
      const scroller = viewport.current;
      const view = scroller.getBoundingClientRect();
      if (event.clientY < view.top + 32) scroller.scrollTop -= 16;
      else if (event.clientY > view.bottom - 32) scroller.scrollTop += 16;
      const rect = canvas.current.getBoundingClientRect();
      const scale = document.width / rect.width;
      const x = (event.clientX - rect.left) * scale;
      const y = (event.clientY - rect.top) * scale;
      const edge = edit.edge;
      let box = adjust(edit.original, Math.round(x - edit.x), Math.round(y - edit.y), edge, document.width, document.height);
      const index = ({ w: 0, n: 1, e: 2, s: 3 })[edge];
      const lines = edge === "n" || edge === "s"
        ? [...gutters.flatMap(item => [item.top, item.bottom]), ...boxes.flatMap(item => item.id === edit.id ? [] : [item.box[1], item.box[3]])]
        : boxes.flatMap(item => item.id === edit.id ? [] : [item.box[0], item.box[2]]);
      const nearest = lines.reduce((best, candidate) => Math.abs(candidate - box[index]) < Math.abs(best - box[index]) ? candidate : best, box[index]);
      if (!event.metaKey && !event.ctrlKey && Math.abs(nearest - box[index]) <= 40) box = adjust(box,
        edge === "w" || edge === "e" ? nearest - box[index] : 0,
        edge === "n" || edge === "s" ? nearest - box[index] : 0, edge, document.width, document.height);
      edit.box = box;
      setDraft({ id: edit.id, box });
      return;
    }
    const edit = drag.current;
    if (!edit || edit.pointerId !== event.pointerId) return;
    edit.clientX = event.clientX;
    edit.clientY = event.clientY;
    updateDrag(edit, edit.clientX, edit.clientY);
    if (!edit.moved || edit.frame) return;

    function scrollAtEdge() {
      edit.frame = 0;
      const scroller = viewport.current;
      const rect = scroller.getBoundingClientRect();
      const margin = 36;
      const delta = edit.clientY < rect.top + margin ? edit.clientY - rect.top - margin
        : Math.max(0, edit.clientY - rect.bottom + margin);
      if (!delta) return;
      const before = scroller.scrollTop;
      scroller.scrollTop += clamp(Math.round(delta / 3), -20, 20);
      if (scroller.scrollTop === before) return;
      updateDrag(edit, edit.clientX, edit.clientY);
      edit.frame = requestAnimationFrame(scrollAtEdge);
    }

    edit.frame = requestAnimationFrame(scrollAtEdge);
  }

  function end(event, cancelled = false) {
    const edit = drag.current;
    if (!edit || edit.pointerId !== event.pointerId) return;
    cancelAnimationFrame(edit.frame);
    if (!cancelled) updateDrag(edit, event.clientX, event.clientY);
    drag.current = null;
    setPointerAction("");
    setDraft(null);
    if (cancelled || !edit.moved) {
      flushPanelRefresh();
      return;
    }
    if (edit.edge === "draw") {
      const [left, top, right, bottom] = edit.box;
      if (left === right || top === bottom) {
        flushPanelRefresh();
        return;
      }
      const id = nextBoxId.current++;
      apply([...boxes, { id, box: edit.box }]);
      setSelected(id);
    } else if (edit.box.some((value, i) => value !== edit.original[i])) {
      replaceBox(edit.id, edit.box);
    }
    flushPanelRefresh();
  }

  function keyboard(event) {
    if (!active || !canEdit) return;
    if (keyboardEditing && canEdit && keyboardShortcut(event)) return;
    if (pending || drag.current) return;
    if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === "z" && !event.shiftKey) {
      event.preventDefault();
      undoEdit();
      if (keyboardEditing && canvas.current?.contains(event.target)) {
        viewport.current.focus({ preventScroll: true });
      }
      return;
    }
    if (event.key === "Escape") {
      if (tapGrab.current) {
        tapGrab.current = null;
        setPointerAction("");
        setDraft(null);
      }
      drawCorner.current = null;
      setPointerAction("");
      setDrawAnchor(null);
      setDrawMode(false);
      setSelected(null);
      viewport.current.focus({ preventScroll: true });
      return;
    }
    const row = boxes.find(item => item.id === selected);
    if (!row) return;
    if (event.key === "Delete" || event.key === "Backspace") {
      event.preventDefault();
      if (!keyboardEditing || !event.repeat) remove();
    }
    const direction = arrows[event.key];
    if (direction) {
      event.preventDefault();
      const edge = event.key === "ArrowUp" || event.key === "ArrowDown"
        ? (event.shiftKey ? "s" : "n")
        : (event.shiftKey ? "e" : "w");
      setKeyboardEdge(edge);
      const axisLines = edge === "n" || edge === "s"
        ? [...gutters.flatMap(item => [item.top, item.bottom]), ...boxes.flatMap(item => item.id === row.id ? [] : [item.box[1], item.box[3]])]
        : boxes.flatMap(item => item.id === row.id ? [] : [item.box[0], item.box[2]]);
      let box = row.box;
      if (!event.metaKey && !event.ctrlKey && !event.altKey) {
        box = jumpEdge(row.box, edge, direction[0] || direction[1], axisLines,
          edge === "n" || edge === "s" ? 0 : 0,
          edge === "n" || edge === "s" ? document.height : document.width);
      }
      if (box === row.box || event.metaKey || event.ctrlKey || event.altKey) {
        const step = event.metaKey || event.ctrlKey ? 1 : event.altKey ? 10 : 1;
        box = adjust(row.box, direction[0] * step, direction[1] * step, edge, document.width, document.height);
      }
      if (box.some((value, index) => value !== row.box[index])) replaceBox(row.id, box);
    }
  }

  keyboardHandler.current = keyboard;
  useEffect(() => {
    function onKeyDown(event) {
      const target = event.target;
      if (target instanceof HTMLElement && target.closest("input, textarea, [contenteditable='true']")) return;
      if (target instanceof HTMLElement && target.closest("select")) return;
      keyboardHandler.current?.(event);
    }
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, []);

  useEffect(() => {
    if (active && canEdit && keyboardEditing) viewport.current?.focus({ preventScroll: true });
  }, [active, canEdit, keyboardEditing]);

  const chapters = seriesList?.find(item => item.name === series)?.chapters ?? [];
  const suspiciousRows = boxes.filter(row => touchesStripBoundary(row.box, document?.width ?? 0, document?.height ?? 0)
    || boxes.some(other => other.id !== row.id
      && Math.max(0, Math.min(row.box[2], other.box[2]) - Math.max(row.box[0], other.box[0]))
        * Math.max(0, Math.min(row.box[3], other.box[3]) - Math.max(row.box[1], other.box[1])) > 0));
  const uncheckedSuspicious = suspiciousRows.filter(row => !reviewed.has(row.id)).length;
  return (
    <section className="flex h-full min-h-0 flex-col gap-3">
      <style>{`
        html[data-panels-cursor="move"], html[data-panels-cursor="move"] * { cursor: grabbing !important; }
        html[data-panels-cursor="vertical"], html[data-panels-cursor="vertical"] * { cursor: ns-resize !important; }
        html[data-panels-cursor="horizontal"], html[data-panels-cursor="horizontal"] * { cursor: ew-resize !important; }
        html[data-panels-cursor="draw"], html[data-panels-cursor="draw"] * { cursor: crosshair !important; }
      `}</style>
      <div className="flex flex-wrap items-end gap-2">
        <div className="grid min-w-0 max-w-64 gap-1">
          <Label htmlFor="panel-series">Series</Label>
          <NativeSelect id="panel-series" className={selectClass} value={series} disabled={!!pending}
            onChange={event => selectChapter(event.target.value, "")}>
            <option value="">Choose series</option>
            {seriesList?.map(item => <option key={item.name}>{item.name}</option>)}
          </NativeSelect>
        </div>
        <div className="grid min-w-0 max-w-64 gap-1">
          <Label htmlFor="panel-chapter">Chapter</Label>
          <NativeSelect id="panel-chapter" className={selectClass} value={chapter} disabled={!series || !!pending}
            onChange={event => selectChapter(series, event.target.value)}>
            <option value="">Choose chapter</option>
            {chapters.map(name => <option key={name}>{name}</option>)}
          </NativeSelect>
        </div>
        <label className="flex h-9 items-center gap-2 text-sm">
          <input type="checkbox" checked={keyboardEditing} onChange={event => {
            const enabled = event.target.checked;
            localStorage.setItem(keyboardSetting, String(enabled));
            setKeyboardEditing(enabled);
            setKeyboardEdge("move");
            setRedo([]);
          }} />
          Fast edit
        </label>
        {keyboardEditing && <Button type="button" variant="outline" onClick={() => help.current.showModal()}>
          Shortcuts
        </Button>}
        <ChapterBatch section="panels" buttonLabel="Batch Detect" disabled={!!pending} />
        <Button type="button" variant="outline" disabled={!hasEdits || !!pending} onClick={() => save(true)}>
          Save All
        </Button>
        {document && !canEdit && <Button aria-live="polite" disabled={!!pending || tileError} onClick={detect}>
          {pending === "detect" ? `Detecting… ${progress}%` : "Detect Panels"}
        </Button>}
        {document && (
          <div role="group" aria-label="Strip zoom" className="flex items-center gap-1">
            <Button type="button" variant="outline" size="icon" aria-label="Zoom out" title="Zoom out"
              disabled={zoomIndex === 0} onClick={() => changeZoom(-1)}>−</Button>
            <span aria-live="polite" className="w-11 text-center text-xs tabular-nums text-muted-foreground">{zoom}%</span>
            <Button type="button" variant="outline" size="icon" aria-label="Zoom in" title="Zoom in"
              disabled={zoomIndex === zoomLevels.length - 1} onClick={() => changeZoom(1)}>+</Button>
          </div>
        )}
      </div>
      {keyboardEditing && (
        <dialog ref={help} aria-labelledby="panel-shortcut-title"
          className="m-auto max-h-[90vh] max-w-lg overflow-auto rounded-xl border border-input bg-background p-5 text-foreground backdrop:bg-black/60">
          <h2 id="panel-shortcut-title" className="mb-2 text-lg font-semibold">Panel shortcuts</h2>
          <p className="mb-3 text-sm">Tab to Chapter artwork to use these shortcuts.</p>
          <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1 text-sm">
            {shortcuts.map(([key, action]) => (
              <div key={key} className="contents"><dt><kbd>{key}</kbd></dt><dd>{action}</dd></div>
            ))}
          </dl>
          <p className="my-3 text-sm">Boundary contact comes from box geometry. Detector confidence is unavailable in saved reviews.</p>
          <form method="dialog"><Button type="submit" variant="outline">Close</Button></form>
        </dialog>
      )}
      {seriesList?.length === 0 && <p className="text-sm text-muted-foreground">Stitch a chapter to review its panels here.</p>}
      {canEdit && (
        <div className="flex flex-wrap items-center gap-2">
          <Button variant="outline" disabled={(selected === null && !selectedMany.size) || !!pending} onClick={remove}>Delete</Button>
          {keyboardEditing && <Button variant={reviewMode ? "default" : "outline"} onClick={() => { setReviewMode(value => !value); setReviewed(new Set()); }}>Review mode</Button>}
          <Button variant="outline" disabled={!undo.length || !!pending} onClick={undoEdit}>Undo</Button>
          {keyboardEditing && <Button variant="outline" disabled={!redo.length || !!pending} onClick={redoEdit}>Redo</Button>}
          <Button variant="outline" disabled={!dirty || !!pending} onClick={() => save()}>
            {pending === "save" ? "Saving…" : pending === "split" ? "Splitting…" : "Save & Split"}
          </Button>
          {splitProgress?.series === series && splitProgress?.chapter === chapter && <span role="status" className="text-xs text-muted-foreground">
            {splitProgress.status === "failed" ? `Split failed: ${splitProgress.error}`
              : `${splitProgress.message}${splitProgress.status === "running" ? ` · ${splitProgress.percent}%` : ""}`}
          </span>}
          <span role="status" className="text-xs text-muted-foreground">{boxes.length} {boxes.length === 1 ? "panel" : "panels"}
            {keyboardEditing && selected !== null && ` · Current box P${String(boxes.findIndex(row => row.id === selected) + 1).padStart(3, "0")} · ${edgeLabels[keyboardEdge]}`}
            {keyboardEditing && ` · ${uncheckedSuspicious} suspicious to check`}
            {drawAnchor && " · Click the bottom-right corner"}
          </span>
          <p className="basis-full text-xs text-muted-foreground">Save &amp; Split writes panel edits and starts splitting images in the background (1,200–3,000 px default height).</p>
          <p className="basis-full text-xs text-muted-foreground">Click empty space twice to draw; corners clicked in black areas snap to the nearest dark-to-art edge. Drag a box to move it, or drag a handle to resize.</p>
        </div>
      )}
      <div ref={viewport} tabIndex={document ? 0 : undefined}
        aria-label="Chapter artwork" onPointerDownCapture={beginDrawing}
        className="min-h-0 flex-1 overflow-auto [scrollbar-width:none] rounded-xl focus-visible:outline focus-visible:outline-white/40">
        {document && (
          <div ref={canvas}
            className={`relative mx-auto select-none ${canEdit && !pending ? "cursor-crosshair" : ""}`}
            style={{ width: document.width * zoom / 100 }}
            onPointerMove={move} onDoubleClick={addFromGap}
            onPointerUp={event => end(event)} onPointerCancel={event => end(event, true)}
            onLostPointerCapture={event => end(event)}>
            {Array.from({ length: Math.ceil(document.height / document.tile_height) }, (_, index) => (
              <img key={`${document.source}-${index}`} data-strip-tile={index}
                src={`/api/panels/tile/${index}?${query}&source=${document.source}`}
                width={document.width} height={Math.min(document.tile_height, document.height - index * document.tile_height)}
                className="block h-auto w-full bg-neutral-900" alt="" draggable={false} loading="lazy"
                onError={() => {
                  if (!tileError) toast.error("Could not load chapter artwork. Reopen the chapter to retry.");
                  setTileError(true);
                }} />
            ))}
            <div className="pointer-events-none absolute inset-0">
              {drawAnchor && <div role="status" aria-label="First corner selected" style={{
                left: `${drawAnchor.x / document.width * 100}%`, top: `${drawAnchor.y / document.height * 100}%`,
              }} className="pointer-events-none absolute z-[100] -translate-x-1/2 -translate-y-1/2">
                <span className="absolute left-1/2 top-1/2 h-8 w-px -translate-x-1/2 -translate-y-1/2 bg-fuchsia-300 shadow-[0_0_3px_black]" />
                <span className="absolute left-1/2 top-1/2 h-px w-8 -translate-x-1/2 -translate-y-1/2 bg-fuchsia-300 shadow-[0_0_3px_black]" />
                <span className="absolute left-1/2 top-1/2 size-3 -translate-x-1/2 -translate-y-1/2 rounded-full border-2 border-white bg-fuchsia-500 shadow-[0_0_0_2px_black]" />
                <span className="absolute left-4 top-[-18px] rounded border border-fuchsia-200 bg-black px-1.5 py-0.5 text-[10px] font-bold leading-none text-white shadow-md">{drawAnchor.snapped ? "START · SNAP" : "START"}</span>
              </div>}
              {draft?.id === null && (
                <div aria-hidden="true" style={boxStyle(draft.box)}
                  className="absolute z-20 border-2 border-dashed border-yellow-300 shadow-[0_0_0_1px_black]" />
              )}
              {boxes.map((row, index) => {
                const bounds = draft?.id === row.id ? draft.box : row.box;
                const id = `P${String(index + 1).padStart(3, "0")}`;
                const chosen = row.id === selected || selectedMany.has(row.id);
                return (
                  <div key={row.id}
                    className={`absolute ${chosen ? "z-10" : ""}`}
                    style={boxStyle(bounds)}>
                    <button type="button" data-panel-id={row.id} aria-label={`Panel ${id}`} aria-pressed={chosen} disabled={!!pending}
                      className={`pointer-events-auto absolute inset-0 touch-none cursor-move ${chosen
                        ? "border-4 border-cyan-300 shadow-[0_0_0_2px_black,0_0_0_5px_#22d3ee,inset_0_0_0_2px_black]"
                        : "border-[3px] border-yellow-300 shadow-[0_0_0_1px_black,inset_0_0_0_1px_black]"}`}
                      onPointerDown={event => begin(event, row, "move")} onFocus={() => setSelected(row.id)}
                      onClick={event => { event.stopPropagation(); setSelected(row.id); }}>
                      <span className={`pointer-events-none absolute -left-0.5 -top-0.5 rounded-br px-1.5 py-0.5 text-[11px] font-semibold text-white ${chosen ? "bg-cyan-700" : "bg-black"}`}>{chosen ? `CURRENT · ${id}` : id}</span>
                    </button>
                    {chosen && handles.map(([edge, position]) => (
                      <button key={edge} type="button" aria-label={`Resize panel ${id}, ${edge}`} data-edge={edge} disabled={!!pending}
                        className={`pointer-events-auto absolute size-3 touch-none rounded-sm border border-black bg-yellow-300 ${position}`}
                        onPointerDown={event => begin(event, row, edge)} />
                    ))}
                  </div>
                );
              })}
            </div>
          </div>
        )}
      </div>
    </section>
  );
}
