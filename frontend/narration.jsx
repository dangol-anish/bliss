import { Copy, FolderOpen, KeyRound, MessageSquare } from "lucide-react";
import { useEffect, useState } from "react";
import { ChapterBatch } from "./chapter-batch.jsx";
import { Button } from "./ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "./ui/card";
import { Separator } from "./ui/separator";
import { Tooltip, TooltipContent, TooltipTrigger } from "./ui/tooltip";
import { toast } from "./notifications";
import { apiRequest } from "./api.js";

async function request(path, body, signal) {
  return apiRequest(path, {
    ...(body === undefined ? {} : {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
    }),
    signal,
  }, "Bliss could not complete the narration action. Check the AI Studio connection and try again.");
}

export function Narration() {
  const [connected, setConnected] = useState(false);
  const [running, setRunning] = useState(false);
  const [startActionsTarget, setStartActionsTarget] = useState(null);
  const [batchBusy, setBatchBusy] = useState(false);
  const [code, setCode] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    let stopped = false;
    let timer;
    const controller = new AbortController();
    async function poll() {
      try {
        const [connection, job] = await Promise.all([
          request("/api/bliss-studio/status", undefined, controller.signal),
          request("/api/narration/job", undefined, controller.signal),
        ]);
        if (stopped) return;
        setConnected(connection.connected);
        setRunning(!!job.running);
        if (connection.connected) setCode("");
      } catch {
        if (!stopped) setConnected(false);
      } finally {
        if (!stopped) timer = setTimeout(poll, 1500);
      }
    }
    poll();
    return () => { stopped = true; clearTimeout(timer); controller.abort(); };
  }, []);

  async function action(path, body, after) {
    setBusy(true);
    try {
      after?.(await request(path, body));
    } catch (error) {
      toast.error(error.message);
    } finally {
      setBusy(false);
    }
  }

  async function copyCode() {
    try {
      await navigator.clipboard.writeText(code);
      toast.success("Pairing code copied");
    } catch {
      toast.error("Could not copy pairing code", { description: "Select the code and copy it manually." });
    }
  }

  return (
    <section className="grid content-start gap-3">
      <h1 className="text-xl font-semibold leading-tight">Narration</h1>
      <div className="grid min-w-0 items-start gap-3 xl:grid-cols-[minmax(0,1.65fr)_minmax(18rem,0.85fr)]">
        <ChapterBatch section="narration" inline startActionsTarget={startActionsTarget} disabled={running && !batchBusy} onBusyChange={setBatchBusy} />
        <Card className="min-w-0 gap-0 border-0 bg-neutral-950/50 py-0 text-foreground shadow-none">
          <CardHeader className="gap-1 px-4 py-4">
            <div className="flex items-center justify-between gap-3">
              <CardTitle className="text-base">AI Studio</CardTitle>
              <span role="status" className="text-xs text-muted-foreground">
                {connected ? "Connected" : "Not connected"}
              </span>
            </div>
          </CardHeader>
          <Separator />
          <CardContent className="grid content-start gap-2 p-4">
            <div className="flex flex-wrap items-center justify-end gap-2">
              <Tooltip>
                <TooltipTrigger asChild>
                  <Button asChild size="icon" variant="outline">
                    <a href="https://aistudio.google.com/prompts/new_chat" target="_blank" rel="noreferrer" aria-label="Open AI Studio chat">
                      <MessageSquare aria-hidden="true" />
                    </a>
                  </Button>
                </TooltipTrigger>
                <TooltipContent>Open AI Studio chat</TooltipContent>
              </Tooltip>
              {connected ? <Button variant="outline" disabled={busy || running}
                onClick={() => action("/api/bliss-studio/disconnect", {}, () => {
                  setConnected(false);
                  setCode("");
                  toast.success("AI Studio extension disconnected");
                })}>Disconnect extension</Button> : <>
                <Tooltip>
                  <TooltipTrigger asChild>
                    <Button size="icon" variant="outline" aria-label="Open extension folder" disabled={busy}
                      onClick={() => action("/api/bliss-studio/open-folder", {})}>
                      <FolderOpen aria-hidden="true" />
                    </Button>
                  </TooltipTrigger>
                  <TooltipContent>Open extension folder</TooltipContent>
                </Tooltip>
                <Tooltip>
                  <TooltipTrigger asChild>
                    <Button size="icon" variant="outline" aria-label="Get pairing code" disabled={busy}
                      onClick={() => action("/api/bliss-studio/code", {}, value => setCode(value.code))}>
                      <KeyRound aria-hidden="true" />
                    </Button>
                  </TooltipTrigger>
                  <TooltipContent>Get pairing code</TooltipContent>
                </Tooltip>
              </>}
            </div>
            <div ref={setStartActionsTarget} className="empty:hidden" />
            {running && !batchBusy && <Button className="w-full" variant="outline" disabled={busy}
              onClick={() => action("/api/narration/stop", {}, () => toast.info("Stopping narration"))}>Stop narration</Button>}
          </CardContent>
          {code && <>
            <Separator />
            <CardContent className="flex min-w-0 items-center gap-2 p-4">
              <code aria-label="AI Studio pairing code" className="min-w-0 flex-1 select-all overflow-x-auto whitespace-nowrap rounded-md border border-input bg-background px-3 py-2 text-sm font-medium tracking-wide">{code}</code>
              <Tooltip>
                <TooltipTrigger asChild>
                  <Button type="button" size="icon" variant="outline" className="shrink-0" aria-label="Copy code" onClick={copyCode}>
                    <Copy aria-hidden="true" />
                  </Button>
                </TooltipTrigger>
                <TooltipContent>Copy code</TooltipContent>
              </Tooltip>
            </CardContent>
          </>}
        </Card>
      </div>
    </section>
  );
}
