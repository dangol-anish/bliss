import { useEffect, useState } from "react";
import { apiRequest } from "./api.js";
import { Button } from "./ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "./ui/card";
import { Separator } from "./ui/separator";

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
    <section className="grid content-start gap-3">
      <h1 className="text-xl font-semibold leading-tight">System</h1>
      {error && !stopping && <p role="alert" className="text-sm text-muted-foreground">{error}</p>}
      {stopping && <p role="status" className="text-sm text-muted-foreground">
        Bliss is stopping. Use your Bliss launcher to reopen it.
      </p>}
      <div className="grid min-w-0 items-start gap-3 xl:grid-cols-[minmax(0,1.65fr)_minmax(18rem,0.85fr)]">
        <Card className="min-w-0 gap-0 border-0 bg-neutral-950/50 py-0 text-foreground shadow-none">
          <CardHeader className="gap-1 px-4 py-4">
            <CardTitle className="text-base">Services</CardTitle>
          </CardHeader>
          <Separator />
          <CardContent className="p-4">
            {!status && <p className="text-sm text-muted-foreground">Checking Bliss…</p>}
            {status && <ul className="divide-y divide-white/10">{status.services.map((service, index) => (
              <li key={`${service.name}-${index}`} className="flex flex-wrap items-center justify-between gap-2 py-2.5 first:pt-0 last:pb-0">
                <span className="text-sm font-medium">{service.name}</span>
                <span className="text-xs capitalize text-muted-foreground">{service.state.replaceAll("-", " ")}</span>
              </li>
            ))}</ul>}
          </CardContent>
        </Card>

        <Card className="min-w-0 gap-0 border-0 bg-neutral-950/50 py-0 text-foreground shadow-none">
          <CardHeader className="gap-1 px-4 py-4">
            <CardTitle className="text-base">Current work</CardTitle>
          </CardHeader>
          <Separator />
          <CardContent className="grid gap-3 p-4">
            {!status ? <p className="text-sm text-muted-foreground">Checking…</p>
              : !status.active?.length ? <p className="text-sm text-muted-foreground">No active tasks</p>
              : <ul className="divide-y divide-white/10">{status.active.map((item, index) => (
                <li key={`${item.id}-${index}`} className="grid gap-1 py-2.5 text-sm first:pt-0 last:pb-0">
                  <span className="font-medium">{item.label}</span>
                  {(item.series || item.chapter) && <span className="text-xs text-muted-foreground">{[item.series, item.chapter].filter(Boolean).join(" · ")}</span>}
                  {Number.isInteger(item.percent) && <span className="text-xs text-muted-foreground">{item.percent}% complete</span>}
                </li>
              ))}</ul>}
            <Button type="button" variant="destructive" disabled={!status || checking || stopping} onClick={reviewStop}>
              {checking ? "Checking…" : "Stop Bliss"}
            </Button>
          </CardContent>
        </Card>
      </div>

      {confirming && <div className="fixed inset-0 z-50 grid place-items-center bg-black/80 p-4">
        <section role="alertdialog" aria-modal="true" aria-labelledby="stop-confirm-title" aria-describedby="stop-confirm-description"
          className="grid w-full max-w-lg gap-4 rounded-xl border border-white/15 bg-neutral-950 p-5 shadow-2xl">
          <h2 id="stop-confirm-title" className="text-lg font-semibold">Stop Bliss?</h2>
          <p id="stop-confirm-description" className="text-sm text-muted-foreground">
            Bliss will close and any unfinished work will stop.
          </p>
          <div className="flex flex-wrap justify-end gap-2">
            <Button type="button" variant="outline" disabled={stopping} onClick={() => setConfirming(false)}>Cancel</Button>
            <Button type="button" variant="destructive" className="hover:bg-[#dc2626] hover:text-white dark:hover:bg-[#dc2626]" disabled={stopping} onClick={stopBliss}>
              {stopping ? "Stopping Bliss…" : "Stop Bliss"}
            </Button>
          </div>
        </section>
      </div>}
    </section>
  );
}
