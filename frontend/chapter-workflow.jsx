import { useEffect, useState } from "react";
import { Button } from "./ui/button";
import { Input } from "./ui/input";
import { Label } from "./ui/label";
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
    <div className="grid max-w-2xl gap-5">
      <header className="grid gap-1">
        <h1 className="text-2xl font-semibold">Download &amp; Prepare</h1>
        <p className="text-sm text-muted-foreground">Add one or more manhwa and chapter ranges. Bliss runs each one through download, renumber, stitch, and panel detection in order.</p>
      </header>
      <form onSubmit={startWorkflow} className="grid gap-4 rounded-xl border border-white/10 bg-neutral-950/50 p-4">
        {entries.map((entry, index) => (
          <fieldset key={entry.id} className="grid gap-3 rounded-lg border border-white/10 p-3">
            <legend className="px-1 text-sm font-medium">Manhwa {index + 1}</legend>
            <div className="grid gap-2">
              <Label htmlFor={`${entry.id}-url`}>Series link</Label>
              <Input id={`${entry.id}-url`} inputMode="url" autoComplete="off" required maxLength={2048}
                placeholder="Webtoon or Weeb Central link" value={entry.url} disabled={running || starting}
                onChange={event => updateEntry(entry.id, "url", event.target.value)} />
            </div>
            <fieldset className="grid grid-cols-2 gap-3">
              <legend className="col-span-2 mb-1 text-sm text-muted-foreground">Chapter positions in this series</legend>
              <div className="grid gap-2">
                <Label htmlFor={`${entry.id}-start`}>From</Label>
                <Input id={`${entry.id}-start`} type="number" min="1" step="1" placeholder="First" value={entry.start} required
                  disabled={running || starting} onChange={event => updateEntry(entry.id, "start", event.target.value)} />
              </div>
              <div className="grid gap-2">
                <Label htmlFor={`${entry.id}-end`}>To</Label>
                <Input id={`${entry.id}-end`} type="number" min="1" step="1" placeholder="Last" value={entry.end} required
                  disabled={running || starting} onChange={event => updateEntry(entry.id, "end", event.target.value)} />
              </div>
            </fieldset>
            {entries.length > 1 && <Button type="button" variant="ghost" className="justify-self-start"
              disabled={running || starting} onClick={() => setEntries(current => current.filter(item => item.id !== entry.id))}>
              Remove manhwa {index + 1}
            </Button>}
          </fieldset>
        ))}
        <Button type="button" variant="outline" className="justify-self-start" disabled={running || starting} onClick={addEntry}>
          Add another manhwa
        </Button>
        <div className="flex flex-wrap gap-2">
          <Button type="submit" disabled={running || starting || entries.some(entry => !entry.url.trim())}>
            {starting ? "Starting…" : running ? "Preparing queue…" : "Download & Prepare queue"}
          </Button>
          <Button type="button" variant="outline" onClick={openFolder}>Open downloads</Button>
          {running && job.stage === "download" && job.can_cancel_download !== false && <Button type="button" variant="ghost" disabled={cancelling} onClick={cancelDownload}>
            {cancelling ? "Cancelling…" : "Cancel download"}
          </Button>}
        </div>
      </form>

      {job && <section aria-live="polite" aria-label="Chapter preparation progress" className="grid gap-3 rounded-xl border border-white/10 p-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2 className="font-medium">What Bliss is doing</h2>
          {job.queue_total > 1 && <span className="text-xs text-muted-foreground">Manhwa {job.queue_index || 1} of {job.queue_total}</span>}
          {job.series && <span className="text-xs text-muted-foreground">{job.series}{job.chapters?.length ? ` · ${job.chapters.length} chapters` : ""}</span>}
        </div>
        {job.queue?.length > 0 && <ol aria-label="Manhwa queue" className="grid gap-1 text-sm">
          {job.queue.map((item, index) => <li key={`${index}-${item.start}-${item.end}`} className="flex flex-wrap justify-between gap-2 rounded bg-white/5 px-3 py-2">
            <span>{item.series || `Manhwa ${index + 1}`} · chapters {item.start}–{item.end}</span>
            <span className="capitalize text-muted-foreground">{item.status}{item.chapters_prepared != null ? ` · ${item.chapters_prepared} prepared` : ""}</span>
          </li>)}
        </ol>}
        <ol className="grid gap-2 sm:grid-cols-2">
          {job.steps?.map((step, index) => (
            <li key={step.key} aria-current={step.status === "running" ? "step" : undefined}
              className={`grid grid-cols-[1.75rem_1fr] items-start gap-2 rounded-lg border p-3 ${step.status === "running" ? "border-cyan-400 bg-cyan-950/30" : step.status === "complete" ? "border-emerald-700/70 bg-emerald-950/20" : step.status === "failed" ? "border-red-700 bg-red-950/20" : "border-white/10"}`}>
              <span className="grid size-7 place-items-center rounded-full bg-black/40 text-xs font-semibold">
                {step.status === "complete" ? "✓" : index + 1}
              </span>
              <span className="grid gap-1">
                <span className="text-sm font-medium">{step.label}</span>
                {step.status === "running" && <progress className="h-1.5 w-full accent-cyan-400" max="100" value={step.percent} />}
                {step.status === "running" && <span className="text-xs text-muted-foreground">{step.percent}%</span>}
              </span>
            </li>
          ))}
        </ol>
        <p role={job.status === "failed" ? "alert" : "status"} className="text-sm text-muted-foreground">{job.message}</p>
        {job.error && <p role="alert" className="text-sm text-red-300">{job.error}</p>}
        {error && <p role="alert" className="text-sm text-red-300">{error}</p>}
        {job.results?.length > 0 && <div className="grid justify-items-start gap-2">
          {job.results.map((result, index) => {
            const panelsUrl = `/?${new URLSearchParams({ series: result.series, chapter: result.first_chapter })}#panels`;
            return <Button key={index} asChild variant="outline">
              <a href={panelsUrl}>Open {result.series} · {result.first_chapter} in Panels</a>
            </Button>;
          })}
        </div>}
      </section>}
      {!job && error && <p role="alert" className="text-sm text-red-300">{error}</p>}
    </div>
  );
}
