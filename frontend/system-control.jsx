import { useEffect, useState } from "react";
import { apiRequest } from "./api.js";
import { Button } from "./ui/button";

export function SystemControl() {
  const [status, setStatus] = useState(null);
  const [error, setError] = useState("");
  const [confirming, setConfirming] = useState(false);
  const [checking, setChecking] = useState(false);
  const [stopping, setStopping] = useState(false);

  async function refresh(signal) {
    const current = await apiRequest("/api/system/status", { signal, cache: "no-store" },
      "Bliss could not list its background work.");
    setStatus(current);
    setError("");
    return current;
  }

  useEffect(() => {
    const controller = new AbortController();
    let timer;
    async function poll() {
      try {
        await refresh(controller.signal);
      } catch (pollError) {
        if (!controller.signal.aborted) setError(pollError.message);
      } finally {
        if (!controller.signal.aborted) timer = setTimeout(poll, 2000);
      }
    }
    poll();
    return () => { controller.abort(); clearTimeout(timer); };
  }, []);

  async function reviewStop() {
    setChecking(true);
    setError("");
    try {
      await refresh();
      setConfirming(true);
    } catch (checkError) {
      setError(checkError.message);
    } finally {
      setChecking(false);
    }
  }

  async function stopBliss() {
    setStopping(true);
    setError("");
    try {
      await apiRequest("/api/system/stop", {
        method: "POST", headers: { "Content-Type": "application/json" }, body: "{}",
      }, "Bliss could not start its shutdown. Try stopping Bliss from the launcher.");
      setConfirming(false);
    } catch (stopError) {
      setError(stopError.message);
      setStopping(false);
    }
  }

  return (
    <section className="grid max-w-2xl gap-5">
      <header className="grid gap-1">
        <h1 className="text-2xl font-semibold">Bliss background work</h1>
        <p className="text-sm text-muted-foreground">
          See what Bliss is running. Stop Bliss closes its local server and ends unfinished work to free the Mac's memory.
        </p>
      </header>

      {error && <p role="alert" className="rounded-lg border border-red-900 bg-red-950/40 p-3 text-sm">{error}</p>}
      {stopping && <p role="status" className="rounded-lg border border-amber-700 bg-amber-950/30 p-3 text-sm">
        Bliss is stopping. Reopen Bliss with <strong>Open Bliss.command</strong> when you want to use it again.
      </p>}

      <div className="grid gap-2 rounded-xl border border-white/10 p-4">
        <h2 className="font-medium">Services</h2>
        {!status && <p className="text-sm text-muted-foreground">Checking Bliss…</p>}
        {status?.services.map((service, index) => (
          <div key={`${service.name}-${index}`} className="grid gap-1 border-t border-white/10 pt-3 first:border-0 first:pt-0">
            <div className="flex flex-wrap items-center gap-2">
              <span className="text-sm font-medium">{service.name}</span>
              <span className="rounded bg-white/10 px-2 py-0.5 text-xs capitalize text-muted-foreground">{service.state}</span>
            </div>
            <p className="text-sm text-muted-foreground">{service.details}</p>
          </div>
        ))}
      </div>

      <div className="grid gap-2 rounded-xl border border-white/10 p-4">
        <h2 className="font-medium">Current work</h2>
        {!status?.active?.length
          ? <p className="text-sm text-muted-foreground">No Bliss tasks are running right now.</p>
          : <ul className="grid gap-2">{status.active.map((item, index) => (
            <li key={`${item.id}-${index}`} className="rounded-lg bg-white/5 p-3 text-sm">
              <span className="font-medium">{item.label}</span>
              {(item.series || item.chapter) && <span className="block text-muted-foreground">{[item.series, item.chapter].filter(Boolean).join(" · ")}</span>}
              {Number.isInteger(item.percent) && <span className="block text-muted-foreground">{item.percent}% complete</span>}
            </li>
          ))}</ul>}
      </div>

      <div className="grid gap-2 rounded-xl border border-red-900/70 bg-red-950/20 p-4">
        <h2 className="font-medium">Stop Bliss</h2>
        <p className="text-sm text-muted-foreground">
          This stops the Bliss server, video encoders, downloads, narration, and other unfinished Bliss work. The browser extension itself stays installed; it will disconnect. If stopped during a file move, the next launch may ask you to recover that work.
        </p>
        <Button type="button" variant="destructive" className="justify-self-start" disabled={!status || checking || stopping}
          onClick={reviewStop}>
          {checking ? "Checking what is running…" : "Review services before stopping"}
        </Button>
      </div>

      {confirming && <div className="fixed inset-0 z-50 grid place-items-center bg-black/80 p-4">
        <section role="alertdialog" aria-modal="true" aria-labelledby="stop-confirm-title" aria-describedby="stop-confirm-description"
          className="grid w-full max-w-lg gap-4 rounded-xl border border-white/15 bg-neutral-950 p-5 shadow-2xl">
          <h2 id="stop-confirm-title" className="text-lg font-semibold">Stop all Bliss work?</h2>
          <div id="stop-confirm-description" className="grid gap-2 text-sm text-muted-foreground">
            <p>Bliss currently reports these services:</p>
            <ul className="list-disc space-y-1 pl-5">
              {status?.services.map((service, index) => <li key={`${service.name}-${index}`}>
                <strong className="text-foreground">{service.name} — {service.state}.</strong> {service.details}
              </li>)}
            </ul>
            {status?.active?.length > 0 && <p>Unfinished tasks stop immediately. Downloaded chapters and completed files remain saved.</p>}
            {!status?.active?.length && <p>No chapter task is active. Bliss itself will close and release its memory.</p>}
            <p>If a backup or renumber operation is in the middle of moving files, Bliss may need recovery when reopened.</p>
          </div>
          <div className="flex flex-wrap justify-end gap-2">
            <Button type="button" variant="outline" disabled={stopping} onClick={() => setConfirming(false)}>Go back</Button>
            <Button type="button" variant="destructive" disabled={stopping} onClick={stopBliss}>
              {stopping ? "Stopping Bliss…" : "OK, stop Bliss"}
            </Button>
          </div>
        </section>
      </div>}
    </section>
  );
}
