import { useEffect, useMemo, useRef, useState } from "react";
import { Button } from "./ui/button";
import { Label } from "./ui/label";
import { NativeSelect } from "./ui/native-select";
import { fieldControlClass } from "./ui/input";
import { toast } from "./notifications.js";

const draftKey = "bliss.geminiHandoff.draft.v2";
const speechPlayground = "https://aistudio.google.com/generate-speech?model=gemini-3.8-flash-tts";

async function request(path, body, method) {
  const response = await fetch(path, body === undefined && !method ? { cache: "no-store" } : {
    method: method || "POST", headers: { "Content-Type": "application/json" },
    ...(body === undefined ? {} : { body: JSON.stringify(body) }),
  });
  const value = await response.json();
  if (!response.ok) throw new Error(typeof value.detail === "string" ? value.detail : "Enzo Audio request failed.");
  return value;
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
    if (!window.confirm(`Delete “${file.title}” permanently?`)) return;
    try {
      await request(`/api/enzo-audio/file/${file.id}`, undefined, "DELETE");
      await refresh();
      toast.success("Saved voiceover deleted");
    } catch (error) {
      toast.error("Could not delete voiceover", { description: error.message });
    }
  }

  async function clearFiles() {
    if (!window.confirm(`Permanently delete all ${files.length} saved Enzo WAV${files.length === 1 ? "" : "s"}? This cannot be undone.`)) return;
    try {
      const result = await request("/api/enzo-audio/files", undefined, "DELETE");
      await refresh();
      toast.success(`${result.deleted} saved voiceover${result.deleted === 1 ? "" : "s"} deleted`);
    } catch (error) {
      toast.error("Could not clear saved voiceovers", { description: error.message });
    }
  }

  return (
    <section className="grid max-w-4xl gap-3">
      <section className="grid gap-2">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <p role="status" className="text-sm text-muted-foreground">
            {status.connected ? "Connected" : status.paired ? "Waiting for AI Studio" : "Not connected"}
            {status.running && ` · ${status.message || "Generating audio…"}`}
          </p>
          {status.paired && <Button variant="outline" size="sm" disabled={status.running} onClick={disconnect}>Disconnect Enzo Audio</Button>}
        </div>
        <div className="flex flex-wrap gap-2">
          <Button variant="outline" size="sm" asChild><a href={speechPlayground} target="_blank" rel="noreferrer">Open speech playground</a></Button>
          <Button variant="outline" size="sm" disabled={status.running} onClick={createPairCode}>Create pairing code</Button>
        </div>
        {pairCode && <div className="flex flex-wrap items-end gap-2">
          <div className="grid min-w-48 flex-1 gap-2">
            <Label htmlFor="enzo-audio-pairing-code">Pairing code</Label>
            <input id="enzo-audio-pairing-code" className={fieldControlClass} readOnly value={pairCode} />
          </div>
          <Button variant="outline" onClick={copyCode}>Copy code</Button>
        </div>}
      </section>

      <section className="grid gap-2">
        {!source && <p className="text-sm text-muted-foreground">No validated Short available.</p>}
        {source && <>
          <div className="grid gap-2 sm:grid-cols-[minmax(0,1fr)_auto] sm:items-end">
            <div className="grid gap-2">
              <Label htmlFor="enzo-audio-short">Short</Label>
              <NativeSelect id="enzo-audio-short" value={String(shortIndex)} className={`${fieldControlClass} pr-8`}
                disabled={busy} onChange={event => setShortIndex(Number(event.target.value))}>
                {source.shorts.map(short => <option key={short.index} value={short.index}>Short {short.index + 1} · {short.title}</option>)}
              </NativeSelect>
            </div>
            <div className="flex gap-2">
              {status.running && <Button type="button" variant="outline" className="w-fit"
                disabled={canceling} onClick={cancelGenerate}>
                {canceling ? "Stopping…" : "Stop"}
              </Button>}
              <Button className="w-fit" disabled={!status.connected || busy || !selected?.narration} onClick={generate}>
                {busy ? "Generating Enzo audio…" : "Generate Enzo Audio"}
              </Button>
            </div>
          </div>
          {status.running && <div role="status" aria-live="polite" className="flex items-center gap-2 rounded-md border border-white/10 px-3 py-2 text-sm text-muted-foreground">
            <span aria-hidden="true" className="h-2 w-2 animate-pulse rounded-full bg-current" />
            <span>{status.message || "Starting Enzo audio generation…"}</span>
          </div>}
        </>}
      </section>

      {files.length > 0 && <section className="grid gap-2 border-t border-white/10 pt-3">
        <div className="flex justify-end">
          <Button variant="outline" size="sm" onClick={clearFiles}>Clear saved WAVs</Button>
        </div>
        {files.map(file => <div key={file.id} className="flex flex-wrap items-center justify-between gap-3 text-sm">
          <div className="min-w-0"><p className="font-medium">{file.series} · {file.title}</p><p className="text-muted-foreground">{file.duration_seconds}s · WAV</p></div>
          <div className="flex gap-2">
            <Button variant="outline" size="sm" onClick={() => removeFile(file)}>Remove</Button>
            <Button variant="outline" size="sm" asChild><a href={`/api/enzo-audio/file/${file.id}`}>Download WAV</a></Button>
            <audio aria-label={`${file.title} Enzo voiceover`} controls preload="none" src={`/api/enzo-audio/file/${file.id}`} />
          </div>
        </div>)}
      </section>}
    </section>
  );
}
