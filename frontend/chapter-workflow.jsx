import { useEffect, useState } from "react";
import { Button } from "./ui/button";
import { Card, CardContent, CardFooter, CardHeader, CardTitle } from "./ui/card.tsx";
import { Input } from "./ui/input";
import { Label } from "./ui/label";
import { Progress } from "./ui/progress.tsx";
import { Separator } from "./ui/separator.tsx";
import { toast } from "./notifications.js";
import { apiRequest } from "./api.js";

const workflowKey = "bliss.chapterWorkflow.active";
const terminal = new Set(["complete", "failed", "cancelled"]);

export function ChapterWorkflow() {
  const [entries, setEntries] = useState([{ id: "manhwa-1", url: "", start: "", end: "" }]);
  const [job, setJob] = useState(null);
  const [error, setError] = useState("");
  const [starting, setStarting] = useState(false);
  const [cancelling, setCancelling] = useState(false);

  useEffect(() => {
    let cancelled = false;
    function restoreQueueEntries(current) {
      if (current?.queue?.length) {
        setEntries(current.queue.map((entry, index) => ({
          id: `restored-${current.id}-${index}`, url: entry.url || "",
          start: String(entry.start ?? ""), end: String(entry.end ?? ""),
        })));
      }
    }
    async function restore() {
      try {
        const current = await apiRequest("/api/workflow/prepare/active", { cache: "no-store" },
          "Could not check whether chapter preparation is running.");
        if (!cancelled && current) {
          setJob(current);
          restoreQueueEntries(current);
          localStorage.setItem(workflowKey, current.id);
          return;
        }
        const id = localStorage.getItem(workflowKey);
        if (!id) return;
        const previous = await apiRequest(`/api/workflow/prepare/${id}`, { cache: "no-store" },
          "The previous preparation record expired. Your downloaded chapters are still available.");
        if (!cancelled) {
          setJob(previous);
          restoreQueueEntries(previous);
        }
      } catch (restoreError) {
        if (!cancelled) setError(restoreError.message);
      }
    }
    restore();
    return () => { cancelled = true; };
  }, []);

  useEffect(() => {
    if (!job?.id || terminal.has(job.status)) return undefined;
    let cancelled = false;
    let timer;
    async function poll() {
      try {
        const current = await apiRequest(`/api/workflow/prepare/${job.id}`, { cache: "no-store" },
          "Could not read chapter progress.");
        if (!cancelled) setJob(current);
      } catch (pollError) {
        if (!cancelled) setError(pollError.message);
      } finally {
        if (!cancelled) timer = setTimeout(poll, 600);
      }
    }
    timer = setTimeout(poll, 300);
    return () => { cancelled = true; clearTimeout(timer); };
  }, [job?.id, job?.status]);

  async function startWorkflow(event) {
    event.preventDefault();
    if (starting || (job && !terminal.has(job.status))) return;
    setError("");
    setStarting(true);
    const progress_id = crypto.randomUUID();
    localStorage.setItem(workflowKey, progress_id);
    try {
      const result = await apiRequest("/api/workflow/prepare", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          entries: entries.map(({ url: itemUrl, start: itemStart, end: itemEnd }) => ({
            url: itemUrl.trim(), start: Number(itemStart), end: Number(itemEnd),
          })),
          progress_id,
        }),
      }, "Could not start chapter preparation.");
      setJob(result);
    } catch (startError) {
      setError(startError.message);
      localStorage.removeItem(workflowKey);
    } finally {
      setStarting(false);
    }
  }

  async function cancelDownload() {
    if (!job?.id || cancelling) return;
    setCancelling(true);
    try {
      await apiRequest(`/api/download/cancel/${job.id}`, { method: "POST" },
        "The download can no longer be cancelled safely.");
    } catch (cancelError) {
      setError(cancelError.message);
    } finally {
      setCancelling(false);
    }
  }

  async function openFolder() {
    try {
      await apiRequest("/api/download/open-folder", {
        method: "POST", headers: { "Content-Type": "application/json" }, body: "{}",
      }, "Could not open the downloads folder.");
    } catch (folderError) {
      toast.error(folderError.message);
    }
  }

  function updateEntry(id, key, value) {
    setEntries(current => current.map(entry => entry.id === id ? { ...entry, [key]: value } : entry));
  }

  function addEntry() {
    setEntries(current => [...current, {
      id: `manhwa-${Date.now()}-${Math.random().toString(16).slice(2)}`, url: "", start: "", end: "",
    }]);
  }

  const running = job?.status === "running";
  return (
    <div className="grid content-start gap-3">
      <h1 className="text-xl font-semibold leading-tight">Download &amp; Prepare</h1>
      <div className="grid min-w-0 items-start gap-3 xl:grid-cols-[minmax(0,1.65fr)_minmax(18rem,0.85fr)]">
        <Card className="min-w-0 gap-0 border-white/10 bg-neutral-950/50 py-0 text-foreground shadow-none">
          <CardHeader className="gap-1 px-4 py-4">
            <CardTitle className="text-base">Manhwa to prepare</CardTitle>
          </CardHeader>
          <Separator />
          <CardContent className="min-w-0 p-4">
            <form id="chapter-prepare-form" onSubmit={startWorkflow} className="grid content-start gap-4">
              {entries.map((entry, index) => (
                <fieldset key={entry.id} className="grid min-w-0 gap-2 border-b border-white/10 pb-4 last:border-b-0 last:pb-0">
                  <legend className="sr-only">Manhwa {index + 1}</legend>
                  <div className="flex min-h-8 items-center justify-between gap-2">
                    <span className="text-sm font-medium">Manhwa {index + 1}</span>
                    {entries.length > 1 && <Button type="button" size="sm" variant="ghost" className="h-8 px-2 text-muted-foreground"
                      disabled={running || starting} onClick={() => setEntries(current => current.filter(item => item.id !== entry.id))}>
                      Remove
                    </Button>}
                  </div>
                  <div className="grid min-w-0 gap-3 md:grid-cols-[minmax(0,1.8fr)_minmax(5.5rem,0.6fr)_minmax(5.5rem,0.6fr)] md:items-end">
                    <div className="grid min-w-0 gap-1.5">
                      <Label htmlFor={`${entry.id}-url`} className="text-xs text-muted-foreground">Series link</Label>
                      <Input id={`${entry.id}-url`} className="h-9 text-sm" inputMode="url" autoComplete="off" required maxLength={2048}
                        placeholder="Paste a Webtoon or Weeb Central link" value={entry.url} disabled={running || starting}
                        onChange={event => updateEntry(entry.id, "url", event.target.value)} />
                    </div>
                    <div className="grid gap-1.5">
                      <Label htmlFor={`${entry.id}-start`} className="text-xs text-muted-foreground">From</Label>
                      <Input id={`${entry.id}-start`} className="h-9 text-sm" type="number" min="1" step="1" placeholder="First"
                        value={entry.start} required disabled={running || starting}
                        onChange={event => updateEntry(entry.id, "start", event.target.value)} />
                    </div>
                    <div className="grid gap-1.5">
                      <Label htmlFor={`${entry.id}-end`} className="text-xs text-muted-foreground">To</Label>
                      <Input id={`${entry.id}-end`} className="h-9 text-sm" type="number" min="1" step="1" placeholder="Last"
                        value={entry.end} required disabled={running || starting}
                        onChange={event => updateEntry(entry.id, "end", event.target.value)} />
                    </div>
                  </div>
                </fieldset>
              ))}
              <Button type="button" size="sm" variant="outline" className="justify-self-start" disabled={running || starting} onClick={addEntry}>
                Add another manhwa
              </Button>
            </form>
          </CardContent>
        </Card>

        <Card className="min-w-0 gap-0 border-white/10 bg-neutral-950/50 py-0 text-foreground shadow-none">
          <CardHeader className="gap-1 px-4 py-4">
            <div className="flex items-center justify-between gap-3">
              <CardTitle className="text-base">{job ? "Preparation progress" : "Queue"}</CardTitle>
              <span className="text-xs text-muted-foreground">{entries.length} {entries.length === 1 ? "entry" : "entries"}</span>
            </div>
          </CardHeader>
          <Separator />
          <CardContent className="grid content-start gap-4 p-4">
            {!job ? (
              <ul aria-label="Queue preview" className="divide-y divide-white/10">
                {entries.map((entry, index) => (
                  <li key={entry.id} className="grid gap-1.5 py-3 first:pt-0 last:pb-0">
                    <div className="flex items-center justify-between gap-3">
                      <span className="text-sm font-medium">Manhwa {index + 1}</span>
                      <span className="text-xs text-muted-foreground">
                        {entry.start || "—"}–{entry.end || "—"}
                      </span>
                    </div>
                    <span className="truncate text-xs text-muted-foreground" title={entry.url}>
                      {entry.url || "Series link needed"}
                    </span>
                  </li>
                ))}
              </ul>
            ) : (
              <section aria-live="polite" aria-label="Chapter preparation progress" className="grid content-start gap-4">
                {job.queue_total > 1 && <p className="text-xs text-muted-foreground">Manhwa {job.queue_index || 1} of {job.queue_total}</p>}
                {job.series && <p className="truncate text-sm font-medium" title={job.series}>{job.series}{job.chapters?.length ? ` · ${job.chapters.length} chapters` : ""}</p>}
                {job.queue?.length > 0 && <ul aria-label="Manhwa queue" className="divide-y divide-white/10">
                  {job.queue.map((item, index) => <li key={`${index}-${item.start}-${item.end}`} className="flex items-center justify-between gap-3 py-2 first:pt-0 last:pb-0 text-xs">
                    <span className="min-w-0 truncate">{item.series || `Manhwa ${index + 1}`} · {item.start}–{item.end}</span>
                    <span className="shrink-0 capitalize text-muted-foreground">{item.status}{item.chapters_prepared != null ? ` · ${item.chapters_prepared} ready` : ""}</span>
                  </li>)}
                </ul>}
                <ol className="grid gap-2">
                  {job.steps?.map(step => (
                    <li key={step.key} aria-current={step.status === "running" ? "step" : undefined} className="grid gap-1.5">
                      <div className="flex items-center justify-between gap-3">
                        <span className="text-sm">{step.label}</span>
                        <span className="shrink-0 text-xs capitalize text-muted-foreground">
                          {step.status === "complete" ? "Done" : step.status === "pending" ? "Waiting" : step.status}
                          {step.status === "running" ? ` · ${step.percent}%` : ""}
                        </span>
                      </div>
                      {step.status === "running" && <Progress aria-label={`${step.label} progress`} className="h-1.5 bg-white/10" value={step.percent} />}
                    </li>
                  ))}
                </ol>
                <p role={job.status === "failed" ? "alert" : "status"} className="text-xs text-muted-foreground">{job.message}</p>
                {job.error && <p role="alert" className="text-xs text-destructive">{job.error}</p>}
                {error && <p role="alert" className="text-xs text-destructive">{error}</p>}
                {job.results?.length > 0 && <div className="grid justify-items-start gap-2">
                  {job.results.map((result, index) => {
                    const panelsUrl = `/?${new URLSearchParams({ series: result.series, chapter: result.first_chapter })}#panels`;
                    return <Button key={index} asChild size="sm" variant="outline">
                      <a href={panelsUrl}>Open {result.series} · {result.first_chapter} in Panels</a>
                    </Button>;
                  })}
                </div>}
              </section>
            )}
            {!job && error && <p role="alert" className="text-xs text-destructive">{error}</p>}
          </CardContent>
          <Separator />
          <CardFooter className="grid gap-2 p-4">
            <Button form="chapter-prepare-form" type="submit" className="w-full"
              disabled={running || starting || entries.some(entry => !entry.url.trim())}>
              {starting ? "Starting…" : running ? "Preparing queue…" : "Download & Prepare"}
            </Button>
            <Button type="button" variant="outline" className="w-full" onClick={openFolder}>Open downloads</Button>
            {running && job.stage === "download" && job.can_cancel_download !== false && <Button type="button" size="sm" variant="ghost" disabled={cancelling} onClick={cancelDownload}>
              {cancelling ? "Cancelling…" : "Cancel download"}
            </Button>}
          </CardFooter>
        </Card>
      </div>
    </div>
  );
}
