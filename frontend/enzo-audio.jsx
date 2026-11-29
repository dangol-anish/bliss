import { ConfirmAction } from "./ui/confirm-action";
import { useEffect, useMemo, useRef, useState } from "react";
import { Button } from "./ui/button";
import { Label } from "./ui/label";
import { Copy, Download, KeyRound, Mic, Trash2 } from "lucide-react";
import { ShortsCard, ShortsIcon, ShortsSelect, shortsColumns } from "./shorts-layout.jsx";
import { SelectItem } from "./ui/select";
import { Input } from "./ui/input";
import { toast } from "./notifications.js";
import { apiRequest } from "./api.js";

const draftKey = "bliss.geminiHandoff.draft.v2";
const speechPlayground = "https://aistudio.google.com/generate-speech?model=gemini-3.8-flash-tts";

function request(path, body, method) {
  return apiRequest(path, body === undefined && !method ? { cache: "no-store" } : {
    method: method || "POST", headers: { "Content-Type": "application/json" },
    ...(body === undefined ? {} : { body: JSON.stringify(body) }),
  }, "Bliss could not complete the Enzo Audio request.");
}

function readValidatedShorts() {
  try {
    const draft = JSON.parse(localStorage.getItem(draftKey) || "null");
    const json = draft?.validatedJson;
    if (!json) return null;
    const merged = JSON.parse(json);
    if (!merged || typeof merged.series !== "string" || !Array.isArray(merged.shorts)) return null;
    const shorts = merged.shorts.map((short, index) => ({
      index,
      title: typeof short.title === "string" ? short.title : `Short ${index + 1}`,
      narration: Array.isArray(short.beats)
        ? short.beats.map(beat => beat?.narration).filter(text => typeof text === "string" && text.trim()).join(" ")
        : "",
    }));
    return { series: merged.series, shorts };
  } catch {
    return null;
  }
}

export function EnzoAudio() {
  const deleteTrigger = useRef(null);
  const [deletion, setDeletion] = useState(null);
  const [source, setSource] = useState(readValidatedShorts);
  const [shortIndex, setShortIndex] = useState(0);
  const [status, setStatus] = useState({ paired: false, connected: false, running: false, message: "" });
  const [pairCode, setPairCode] = useState("");
  const [files, setFiles] = useState([]);
  const [busy, setBusy] = useState(false);
  const [canceling, setCanceling] = useState(false);
  const cancelIntent = useRef(false);

  useEffect(() => {
    const update = () => { setSource(readValidatedShorts()); setShortIndex(0); };
    window.addEventListener("bliss:gemini-handoff-updated", update);
    window.addEventListener("storage", update);
    return () => {
      window.removeEventListener("bliss:gemini-handoff-updated", update);
      window.removeEventListener("storage", update);
    };
  }, []);

  async function refresh() {
    try {
      const [connection, saved] = await Promise.all([request("/api/enzo-audio/status"), request("/api/enzo-audio/files")]);
      setStatus(connection);
      setFiles(saved);
    } catch (error) {
      setStatus(current => ({ ...current, connected: false, message: error.message }));
    }
  }

  useEffect(() => {
    refresh();
    const timer = window.setInterval(refresh, 2000);
    return () => window.clearInterval(timer);
  }, []);

  const selected = useMemo(() => source?.shorts?.[shortIndex] || null, [source, shortIndex]);

  async function createPairCode() {
    try {
      const value = await request("/api/enzo-audio/code", {});
      setPairCode(value.code);
      toast.success("Enzo Audio pairing code created", { description: "It expires in five minutes." });
    } catch (error) {
      toast.error("Could not create a pairing code", { description: error.message });
    }
  }

  async function copyCode() {
    try {
      await navigator.clipboard.writeText(pairCode);
      toast.success("Copied Enzo Audio pairing code");
    } catch {
      toast.error("Clipboard access is unavailable", { description: "Select and copy the code manually." });
    }
  }

  async function disconnect() {
    try {
      await request("/api/enzo-audio/disconnect", {});
      setPairCode("");
      await refresh();
      toast.success("Enzo Audio disconnected");
    } catch (error) {
      toast.error("Could not disconnect Enzo Audio", { description: error.message });
    }
  }

  async function generate() {
    if (!source || !selected?.narration || busy) return;
    cancelIntent.current = false;
    setBusy(true);
    try {
      const value = await request("/api/enzo-audio/generate", {
        series: source.series, title: selected.title, narration: selected.narration,
      });
      await refresh();
      toast.success("Enzo voiceover is ready", { description: `${value.duration_seconds}s WAV` });
    } catch (error) {
      if (!cancelIntent.current) toast.error("Enzo voiceover could not be generated", { description: error.message });
    } finally {
      cancelIntent.current = false;
      setBusy(false);
      setCanceling(false);
    }
  }

  async function cancelGenerate() {
    cancelIntent.current = true;
    setCanceling(true);
    try {
      const result = await request("/api/enzo-audio/cancel", {});
      if (result.cancelled) toast.success("Stopping Enzo Audio…");
      else {
        cancelIntent.current = false;
        toast.error("No Enzo Audio generation is running.");
      }
    } catch (error) {
      cancelIntent.current = false;
      toast.error("Could not stop Enzo Audio", { description: error.message });
      setCanceling(false);
    }
  }

  async function removeFile(file) {
    try {
      await request(`/api/enzo-audio/file/${file.id}`, undefined, "DELETE");
      await refresh();
      toast.success("Saved voiceover deleted");
    } catch (error) {
      toast.error("Could not delete voiceover", { description: error.message });
    }
  }

  async function clearFiles() {
    try {
      const result = await request("/api/enzo-audio/files", undefined, "DELETE");
      await refresh();
      toast.success(`${result.deleted} saved voiceover${result.deleted === 1 ? "" : "s"} deleted`);
    } catch (error) {
      toast.error("Could not clear saved voiceovers", { description: error.message });
    }
  }

  return (
    <div className="grid gap-3">
      <div className={shortsColumns}>
        <ShortsCard title="Voiceover">
          {source ? <ShortsSelect id="enzo-audio-short" label="Short" value={String(shortIndex)}
            disabled={busy} onValueChange={value => setShortIndex(Number(value))}>
            {source.shorts.map(short => <SelectItem key={short.index} value={String(short.index)}>{short.title}</SelectItem>)}
          </ShortsSelect> : <p className="text-sm text-muted-foreground">Validate a Short in Gemini Handoff first.</p>}
          {status.running && <p role="status" className="text-sm text-muted-foreground">{status.message || "Generating audio…"}</p>}
        </ShortsCard>
        <ShortsCard title="AI Studio" actions={<span role="status" className="text-xs text-muted-foreground">
          {status.connected ? "Connected" : status.paired ? "Waiting for AI Studio" : "Not connected"}
        </span>}>
          <div className="grid grid-cols-[minmax(0,1fr)_auto_auto] items-center gap-2">
            <Button disabled={!status.connected || busy || !selected?.narration} onClick={generate}>
            {busy ? "Generating…" : "Generate Enzo Audio"}
          </Button>
            <ShortsIcon label="Open speech playground" icon={Mic} href={speechPlayground} external />
            <ShortsIcon label="Get pairing code" icon={KeyRound} disabled={status.running} onClick={createPairCode} />
          </div>
            {status.paired && <Button variant="outline" size="sm" disabled={status.running} onClick={disconnect}>Disconnect</Button>}
          {pairCode && <div className="flex min-w-0 items-end gap-2">
            <div className="grid min-w-0 flex-1 gap-1.5">
              <Label htmlFor="enzo-audio-pairing-code" className="text-xs text-muted-foreground">Pairing code</Label>
              <Input id="enzo-audio-pairing-code" className="select-all font-mono" readOnly value={pairCode} />
            </div>
            <ShortsIcon label="Copy code" icon={Copy} onClick={copyCode} />
          </div>}
          {status.running && <Button variant="outline" disabled={canceling} onClick={cancelGenerate}>
            {canceling ? "Stopping…" : "Stop generation"}
          </Button>}
        </ShortsCard>
      </div>

      {files.length > 0 && <ShortsCard title="Saved voiceovers"
        actions={<ShortsIcon label="Delete all saved voiceovers" icon={Trash2} danger onClick={event => { deleteTrigger.current = event.currentTarget; setDeletion({ all: true }); }} />}>
        <ul className="divide-y divide-white/10">
          {files.map(file => <li key={file.id} className="grid min-w-0 grid-cols-[minmax(0,1fr)_auto] items-center gap-x-3 gap-y-1.5 py-2 first:pt-0 last:pb-0 lg:grid-cols-[minmax(0,1fr)_minmax(14rem,22rem)_auto]">
            <div className="min-w-0">
              <p className="break-words text-sm font-medium">{file.series} · {file.title}</p>
              <p className="text-xs text-muted-foreground">{file.duration_seconds}s · WAV</p>
            </div>
            <audio className="col-span-2 row-start-2 block h-9 w-full max-w-sm lg:col-span-1 lg:col-start-2 lg:row-start-1" aria-label={`${file.title} Enzo voiceover`} controls preload="none" src={`/api/enzo-audio/file/${file.id}`} />
            <div className="col-start-2 row-start-1 flex gap-2 lg:col-start-3">
              <ShortsIcon label={`Download ${file.title}`} icon={Download} href={`/api/enzo-audio/file/${file.id}`} download />
              <ShortsIcon label={`Delete ${file.title}`} icon={Trash2} danger onClick={event => { deleteTrigger.current = event.currentTarget; setDeletion({ file }); }} />
            </div>
          </li>)}
        </ul>
      </ShortsCard>}

      <ConfirmAction returnFocus={deleteTrigger} confirmLabel="Delete" open={!!deletion} onClose={() => setDeletion(null)}
        title={deletion?.all ? "Delete all saved voiceovers?" : "Delete voiceover?"}
        description={deletion?.all ? `${files.length} saved WAV files will be permanently deleted.` : `“${deletion?.file?.title}” will be permanently deleted.`}
        onConfirm={() => deletion?.all ? clearFiles() : deletion?.file && removeFile(deletion.file)} />
    </div>
  );
}
