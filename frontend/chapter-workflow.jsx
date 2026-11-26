import { useEffect, useState } from "react";
import { Button } from "./ui/button";
import { Input } from "./ui/input";
import { Label } from "./ui/label";
import { toast } from "./notifications.js";

const workflowKey = "bliss.chapterWorkflow.active";
const terminal = new Set(["complete", "failed", "cancelled"]);

async function readResponse(response, fallback) {
  const result = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(typeof result.detail === "string" ? result.detail : fallback);
  return result;
}

export function ChapterWorkflow() {
  const [url, setUrl] = useState("");
  const [start, setStart] = useState("");
  const [end, setEnd] = useState("");
  const [job, setJob] = useState(null);
  const [error, setError] = useState("");
  const [starting, setStarting] = useState(false);
  const [cancelling, setCancelling] = useState(false);

  useEffect(() => {
    let cancelled = false;
    async function restore() {
      try {
        const active = await fetch("/api/workflow/prepare/active", { cache: "no-store" });
        if (!active.ok) return;
        const current = await active.json();
        if (!cancelled && current) {
          setJob(current);
          localStorage.setItem(workflowKey, current.id);
          return;
        }
        const id = localStorage.getItem(workflowKey);
        if (!id) return;
        const response = await fetch(`/api/workflow/prepare/${id}`, { cache: "no-store" });
        if (response.ok && !cancelled) setJob(await response.json());
      } catch {
        // The page remains usable if a previous workflow is no longer available.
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
        const response = await fetch(`/api/workflow/prepare/${job.id}`, { cache: "no-store" });
        const current = await readResponse(response, "Could not read chapter progress.");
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
      const response = await fetch("/api/workflow/prepare", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          url: url.trim(), start: Number(start), end: Number(end), progress_id,
        }),
      });
      setJob(await readResponse(response, "Could not start chapter preparation."));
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
      const response = await fetch(`/api/download/cancel/${job.id}`, { method: "POST" });
      if (!response.ok) throw new Error("The download can no longer be cancelled.");
    } catch (cancelError) {
      setError(cancelError.message);
    } finally {
      setCancelling(false);
    }
  }

  async function openFolder() {
    try {
      const response = await fetch("/api/download/open-folder", {
        method: "POST", headers: { "Content-Type": "application/json" }, body: "{}",
      });
      if (!response.ok) await readResponse(response, "Could not open the downloads folder.");
    } catch (folderError) {
      toast.error(folderError.message);
    }
  }

  const running = job?.status === "running";
  const panelsUrl = job?.series && job?.chapters?.length
    ? `/?${new URLSearchParams({ series: job.series, chapter: job.chapters[0] })}#panels`
    : "#panels";
  return (
    <div className="grid max-w-2xl gap-5">
      <header className="grid gap-1">
        <h1 className="text-2xl font-semibold">Download &amp; Prepare</h1>
        <p className="text-sm text-muted-foreground">Enter a series link and chapter range. Bliss downloads, renumbers, stitches, then detects panels for you.</p>
      </header>
      <form onSubmit={startWorkflow} className="grid gap-4 rounded-xl border border-white/10 bg-neutral-950/50 p-4">
        <div className="grid gap-2">
          <Label htmlFor="workflow-url">Series link</Label>
          <Input id="workflow-url" inputMode="url" autoComplete="off" required maxLength={2048}
            placeholder="Webtoon or Weeb Central link" value={url} disabled={running || starting}
            onChange={event => setUrl(event.target.value)} />
        </div>
        <fieldset className="grid grid-cols-2 gap-3">
          <legend className="col-span-2 mb-1 text-sm font-medium">Chapter range (positions in the series list)</legend>
          <div className="grid gap-2">
            <Label htmlFor="workflow-start">From</Label>
            <Input id="workflow-start" type="number" min="1" step="1" placeholder="First" value={start} required
              disabled={running || starting} onChange={event => setStart(event.target.value)} />
          </div>
          <div className="grid gap-2">
            <Label htmlFor="workflow-end">To</Label>
            <Input id="workflow-end" type="number" min="1" step="1" placeholder="Last" value={end} required
              disabled={running || starting} onChange={event => setEnd(event.target.value)} />
          </div>
        </fieldset>
        <div className="flex flex-wrap gap-2">
          <Button type="submit" disabled={running || starting || !url.trim()}>
            {starting ? "Starting…" : running ? "Preparing…" : "Download & Prepare"}
          </Button>
          <Button type="button" variant="outline" onClick={openFolder}>Open downloads</Button>
          {running && job.stage === "download" && <Button type="button" variant="ghost" disabled={cancelling} onClick={cancelDownload}>
            {cancelling ? "Cancelling…" : "Cancel download"}
          </Button>}
        </div>
      </form>

      {job && <section aria-live="polite" aria-label="Chapter preparation progress" className="grid gap-3 rounded-xl border border-white/10 p-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2 className="font-medium">What Bliss is doing</h2>
          {job.series && <span className="text-xs text-muted-foreground">{job.series}{job.chapters?.length ? ` · ${job.chapters.length} chapters` : ""}</span>}
        </div>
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
        {job.status === "complete" && <Button asChild variant="outline" className="justify-self-start">
          <a href={panelsUrl}>Open first downloaded chapter in Panels</a>
        </Button>}
      </section>}
      {!job && error && <p role="alert" className="text-sm text-red-300">{error}</p>}
    </div>
  );
}
