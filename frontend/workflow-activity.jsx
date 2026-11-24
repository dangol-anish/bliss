import { useEffect, useState } from "react";

export function WorkflowActivity() {
  const [operations, setOperations] = useState([]);

  useEffect(() => {
    const controller = new AbortController();
    let timer;
    let previous = [];
    async function poll() {
      try {
        const response = await fetch("/api/workflow/active", {
          signal: controller.signal,
          cache: "no-store",
        });
        if (!response.ok) return;
        const active = await response.json();
        if (controller.signal.aborted) return;
        const ids = new Set(active.map(operation => operation.id));
        for (const stage of new Set(previous.filter(operation => !ids.has(operation.id))
          .map(operation => operation.stage))) {
          if (active.some(operation => operation.stage === stage)) continue;
          window.dispatchEvent(new CustomEvent("bliss-batch-complete", { detail: stage }));
        }
        previous = active;
        setOperations(active);
      } catch {
        // Retain the last known state while reconnecting.
      } finally {
        if (!controller.signal.aborted) timer = setTimeout(poll, 750);
      }
    }
    poll();
    return () => {
      controller.abort();
      clearTimeout(timer);
    };
  }, []);

  if (!operations.length) return null;
  return <section aria-label="Background activity" role="status" aria-live="polite"
    className="mx-1 mt-2 grid gap-2 rounded-lg border border-white/15 bg-neutral-900 px-3 py-2 sm:mx-5 sm:grid-cols-[minmax(0,1fr)_auto] sm:items-center sm:px-4">
    <ul aria-label="Active operations" className="grid gap-2">
      {operations.map(({ id, stage, label, percent, series, chapter, end_chapter }) =>
        <li key={id}>
          <a href={`#${stage}`} className="flex min-w-0 items-center justify-between gap-3 hover:text-white">
            <span className="min-w-0">
              <span className="block text-xs font-medium text-muted-foreground">In progress · {label}</span>
              {series && <span className="block truncate text-sm">{series} · {chapter}{end_chapter && end_chapter !== chapter ? `–${end_chapter}` : ""}</span>}
            </span>
            <span className="shrink-0 text-sm font-semibold tabular-nums">{Number.isInteger(percent) ? `${percent}%` : "Running"}</span>
          </a>
        </li>)}
    </ul>
  </section>;
}
