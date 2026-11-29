import { useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { Button } from "./ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "./ui/card";
import { Label } from "./ui/label";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "./ui/select.tsx";
import { Separator } from "./ui/separator";
import { toast } from "./notifications";
import { batchRequest, batchSections, runBatchItem } from "./chapter-batch.js";

function itemName({ series, chapter, end_chapter }) {
  return `${series} · ${chapter}${end_chapter && end_chapter !== chapter ? ` to ${end_chapter}` : ""}`;
}

export function ChapterBatch({ section, buttonLabel = "Batch", disabled = false, inline = false, startActionsTarget, renderResults, onBusyChange }) {
  const config = batchSections[section];
  const dialog = useRef(null);
  const stop = useRef(false);
  const running = useRef(false);
  const nextId = useRef(1);
  const [catalog, setCatalog] = useState([]);
  const [rows, setRows] = useState([{ id: 0, series: "", chapter: "", end_chapter: "" }]);
  const [busy, setBusy] = useState(false);
  const [progress, setProgress] = useState("");
  const [stopping, setStopping] = useState(false);
  const [error, setError] = useState("");
  const [results, setResults] = useState([]);
  const [review, setReview] = useState(null);

  async function loadCatalog() {
    try {
      const next = await batchRequest(`/api/${config.catalog}/series`);
      setCatalog(next);
      setRows(current => current.map((row, index) => {
        const chapters = next.find(item => item.name === row.series)?.chapters;
        if (!chapters) return {
          ...row, series: section === "preview" && index === 0 ? next.find(item => item.chapters.length)?.name ?? "" : "",
          chapter: "", end_chapter: "",
        };
        if (!chapters.includes(row.chapter)) return { ...row, chapter: "", end_chapter: "" };
        return chapters.includes(row.end_chapter) ? row : { ...row, end_chapter: "" };
      }));
    } catch (failure) {
      setError(failure.message);
    }
  }

  useEffect(() => {
    if (inline) loadCatalog();
  }, [inline]);

  useEffect(() => {
    onBusyChange?.(busy);
  }, [busy, onBusyChange]);

  async function open() {
    dialog.current.showModal();
    await loadCatalog();
  }

  function update(id, values) {
    setRows(current => current.map(row => row.id === id ? { ...row, ...values } : row));
  }

  function start(action) {
    if (running.current) return;
    const items = new Map();
    for (const { series, chapter, end_chapter } of rows) {
      const chapters = catalog.find(entry => entry.name === series)?.chapters ?? [];
      const first = chapters.indexOf(chapter);
      const last = chapters.indexOf(end_chapter || chapter);
      if (first < 0 || last < first) {
        setError("Choose a valid series and range in every row.");
        return;
      }
      const ranges = config.perChapter
        ? chapters.slice(first, last + 1).map(chapter => ({ series, chapter }))
        : [{ series, chapter, end_chapter: chapters[last] }];
      for (const range of ranges) items.set(JSON.stringify(range), range);
    }
    const queue = [...items.values()];
    if (action === "narrate") {
      const seriesOrder = [...new Set(queue.map(item => item.series))];
      const rank = new Map(catalog.map(entry => [entry.name, new Map(entry.chapters.map((name, index) => [name, index]))]));
      queue.sort((a, b) => seriesOrder.indexOf(a.series) - seriesOrder.indexOf(b.series)
        || rank.get(a.series).get(a.chapter) - rank.get(b.series).get(b.chapter));
    }
    setResults([]);
    stop.current = false;
    advance(action, queue, 0);
  }

  async function advance(action, queue, index) {
    if (running.current) return;
    running.current = true;
    setBusy(true);
    setError("");
    let current = queue[index];
    try {
      for (; index < queue.length && !stop.current; index++) {
        current = queue[index];
        const label = itemName(current);
        const report = value => setProgress(`${index + 1}/${queue.length} · ${label} · ${Math.floor(value)}%`);
        report(0);
        const result = await runBatchItem(action, current, report, () => stop.current);
        if (result?.review && !stop.current) {
          setReview({ ...result.review, action, queue, index, label });
          return;
        }
        if (result?.watch) setResults(previous => [...previous, { label, ...result }]);
      }
      if (stop.current) toast.info("Batch stopped");
      else toast.success("Batch complete");
    } catch (failure) {
      if (action === "narrate" && !stop.current && !failure.alertPlayed) {
        batchRequest("/api/narration/alert", {}).catch(() => {});
      }
      setError(`${itemName(current)} — ${failure.message}`);
    } finally {
      running.current = false;
      setBusy(false);
      setStopping(false);
      setProgress("");
      window.dispatchEvent(new CustomEvent("bliss-batch-complete", { detail: section }));
    }
  }

  async function decide(decision) {
    if (running.current) return;
    running.current = true;
    setBusy(true);
    setError("");
    try {
      await batchRequest(`/api/narration/review/${decision}`, review.selection);
      setReview(null);
    } catch (failure) {
      setError(failure.message);
      return;
    } finally {
      running.current = false;
      setBusy(false);
    }
    if (decision === "accept") {
      advance(review.action, review.queue, review.index + 1);
    } else {
      toast.info("Narration rejected. Batch stopped.");
      window.dispatchEvent(new CustomEvent("bliss-batch-complete", { detail: section }));
    }
  }

  function close(event) {
    if (running.current) {
      event?.preventDefault();
      return;
    }
    dialog.current.close();
  }

  const startActions = config.actions.map(([action, label]) => <Button type="button" key={action}
          className={inline ? "w-full" : ""} disabled={busy || disabled || rows.some(row => !row.chapter)} onClick={() => start(action)}>{inline && section === "narration" ? "Start narration batch" : label}</Button>);

  const form = <div className="grid gap-3">
    {!inline && <div className="flex items-center justify-between gap-3">
      <h2 id={`${section}-batch-title`} className="text-sm font-semibold">Batch chapters</h2>
      <Button type="button" size="sm" variant="ghost" disabled={busy} onClick={() => close()}>Close</Button>
    </div>}
    {review ? <>
      <p className="text-sm">{review.label}</p>
      <div className="max-h-[55dvh] overflow-auto whitespace-pre-wrap rounded-md border border-white/15 p-3 text-sm">
        {review.script}
      </div>
      <div className="flex flex-wrap gap-2">
        <Button type="button" disabled={busy} onClick={() => decide("accept")}>Accept &amp; Continue</Button>
        <Button type="button" variant="outline" disabled={busy} onClick={() => decide("reject")}>Reject</Button>
        <Button type="button" variant="ghost" disabled={busy} onClick={() => { setReview(null); setError(""); }}>
          End Batch
        </Button>
      </div>
    </> : <>
      {rows.map(row => {
        const entry = catalog.find(item => item.name === row.series);
        const chapters = entry?.chapters ?? [];
        const range = entry?.ranges?.find(group => group.includes(row.chapter)) ?? chapters;
        const id = `${section}-batch-${row.id}`;
        return (
          <div key={row.id} className="grid min-w-0 gap-3 border-b border-white/10 pb-3 sm:grid-cols-[2fr_1fr_1fr_auto] sm:items-end">
            <div className="grid min-w-0 gap-1.5">
              <Label htmlFor={`${id}-series`} className="text-xs text-muted-foreground">Series</Label>
              <Select value={row.series} disabled={busy || disabled} onValueChange={value => update(row.id, { series: value, chapter: "", end_chapter: "" })}>
                <SelectTrigger id={`${id}-series`} aria-label="Series"><SelectValue placeholder="Choose series">{entry?.name}</SelectValue></SelectTrigger>
                <SelectContent>{catalog.map(item => <SelectItem key={item.name} value={item.name}>{item.name}</SelectItem>)}</SelectContent>
              </Select>
            </div>
            <div className="grid min-w-0 gap-1.5">
              <Label htmlFor={`${id}-from`} className="text-xs text-muted-foreground">From chapter</Label>
              <Select value={row.chapter} disabled={busy || disabled || !row.series}
                onValueChange={value => update(row.id, { chapter: value, end_chapter: "" })}>
                <SelectTrigger id={`${id}-from`}><SelectValue placeholder="Choose chapter" /></SelectTrigger>
                <SelectContent>{chapters.map(name => <SelectItem key={name} value={name}>{name}</SelectItem>)}</SelectContent>
              </Select>
            </div>
            <div className="grid min-w-0 gap-1.5">
              <Label htmlFor={`${id}-to`} className="text-xs text-muted-foreground">To chapter (optional)</Label>
              <Select value={row.end_chapter} disabled={busy || disabled || !row.chapter}
                onValueChange={value => update(row.id, { end_chapter: value })}>
                <SelectTrigger id={`${id}-to`}><SelectValue placeholder={row.chapter ? "Same as From" : "Choose From first"} /></SelectTrigger>
                <SelectContent>{(row.chapter ? range.slice(range.indexOf(row.chapter)) : []).map(name => <SelectItem key={name} value={name}>{name}</SelectItem>)}</SelectContent>
              </Select>
            </div>
            {rows.length > 1 && <Button type="button" variant="ghost" disabled={busy || disabled}
              onClick={() => setRows(current => current.filter(item => item.id !== row.id))}>Remove</Button>}
          </div>
        );
      })}
      <div className={inline ? "grid gap-2" : "flex flex-wrap gap-2"}>
        <Button type="button" size={inline ? "sm" : "default"} variant="outline" className={inline ? "justify-self-start" : ""} disabled={busy || disabled || !catalog.length} onClick={() => {
          const id = nextId.current++;
          setRows(current => [...current, { id, series: "", chapter: "", end_chapter: "" }]);
        }}>{inline ? "Add another manhwa" : "Add another range"}</Button>
        {startActionsTarget ? createPortal(startActions, startActionsTarget) : startActions}
        {busy && <Button type="button" className={inline ? "w-full" : ""} variant="ghost"
          disabled={stopping} onClick={() => { stop.current = true; setStopping(true); }}>
          {stopping ? "Stopping…" : "Stop Batch"}</Button>}
      </div>
    </>}
    {progress && <p role="status" className="text-sm text-muted-foreground">{progress}</p>}
    {error && <p role="alert" className="text-sm">{error}</p>}
    {results.length > 0 && renderResults?.(results)}
  </div>;

  if (inline) return (
    <Card className="min-w-0 gap-0 border-0 bg-neutral-950/50 py-0 text-foreground shadow-none">
      <CardHeader className="gap-1 px-4 py-4">
        <CardTitle className="text-base">{section === "preview" ? "Preview batch" : "Narration batch"}</CardTitle>
      </CardHeader>
      <Separator />
      <CardContent className="grid min-w-0 gap-4 p-4">{form}</CardContent>
    </Card>
  );

  return (
    <>
      <Button type="button" variant="outline" disabled={disabled} onClick={open}>{buttonLabel}</Button>
      <dialog ref={dialog} aria-labelledby={`${section}-batch-title`} onCancel={close}
        className="fixed inset-0 m-auto max-h-[85dvh] w-[calc(100%-2rem)] max-w-2xl overflow-auto rounded-xl border border-white/15 bg-neutral-950 p-4 text-foreground backdrop:bg-black/75">
        {form}
      </dialog>
    </>
  );
}
