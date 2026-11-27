import { useEffect, useState, useSyncExternalStore } from "react";
import { flushSync } from "react-dom";
import { createRoot } from "react-dom/client";
import { ChapterBatch } from "./chapter-batch.jsx";
import { ChapterWorkflow } from "./chapter-workflow.jsx";
import { Backup } from "./backup.jsx";
import { Button } from "./ui/button";
import { Narration } from "./narration.jsx";
import { RecapPreview } from "./recap-preview.jsx";
import { Panels } from "./panels.jsx";
import { SplitStrip } from "./split-strip.jsx";
import { GeminiHandoff } from "./gemini-handoff.jsx";
import { EnzoAudio } from "./enzo-audio.jsx";
import { ShortVideo } from "./short-video.jsx";
import { Stitch } from "./stitch.jsx";
import { WorkflowActivity } from "./workflow-activity.jsx";
import { SystemControl } from "./system-control.jsx";

const workspaceClass = "min-w-0 flex-1 px-1 py-4 sm:px-5 sm:py-6";

function subscribeToStep(callback) {
  window.addEventListener("hashchange", callback);
  return () => window.removeEventListener("hashchange", callback);
}

function currentStep() {
  const hash = window.location.hash;
  if (["#gemini-handoff", "#enzo-audio", "#short-video"].includes(hash)) return "#shorts";
  return ["#stitch", "#panels", "#split-strip", "#narration", "#preview", "#shorts", "#backup", "#system"].includes(hash) ? hash : "#downloader";
}

function DownloaderLayout() {
  const step = useSyncExternalStore(subscribeToStep, currentStep);
  const [shortsTab, setShortsTab] = useState("gemini-handoff");
  useEffect(() => {
    function selectLinkedTab() {
      const hash = window.location.hash.slice(1);
      if (["gemini-handoff", "enzo-audio", "short-video"].includes(hash)) setShortsTab(hash);
    }
    selectLinkedTab();
    return subscribeToStep(selectLinkedTab);
  }, []);
  useEffect(() => {
    const pageNames = {
      "#downloader": "Downloader",
      "#panels": "Panels",
      "#stitch": "Stitch",
      "#split-strip": "Split Strip",
      "#narration": "Narration",
      "#preview": "Preview",
      "#shorts": "Shorts",
      "#backup": "Backup",
      "#system": "System & Stop",
    };
    document.title = `${pageNames[step] || "Downloader"} | Bliss`;
  }, [step]);
  const stitchSelected = step === "#stitch";
  const panelsSelected = step === "#panels";
  const previewSelected = step === "#preview";
  const narrationSelected = step === "#narration";
  const shortsSelected = step === "#shorts";
  const backupSelected = step === "#backup";
  const systemSelected = step === "#system";
  const splitSelected = step === "#split-strip";

  return (
    <>
      <aside className="w-32 shrink-0 rounded-2xl border border-white/10 bg-neutral-950/90 p-2 backdrop-blur-xl sm:w-48 sm:p-3">
        <div className="px-2.5 py-3 text-sm font-semibold">Bliss</div>
        <nav aria-label="Workflow" className="grid gap-1">
          <Button asChild variant={step === "#downloader" ? "secondary" : "ghost"} className="w-full justify-start">
            <a href="#downloader" aria-current={step === "#downloader" ? "page" : undefined}>Download &amp; Prepare</a>
          </Button>
          <Button asChild variant={panelsSelected ? "secondary" : "ghost"} className="w-full justify-start">
            <a href="#panels" aria-current={panelsSelected ? "page" : undefined}>Panels</a>
          </Button>
          <Button asChild variant={narrationSelected ? "secondary" : "ghost"} className="w-full justify-start">
            <a href="#narration" aria-current={narrationSelected ? "page" : undefined}>Narration</a>
          </Button>
          <Button asChild variant={previewSelected ? "secondary" : "ghost"} className="w-full justify-start">
            <a href="#preview" aria-current={previewSelected ? "page" : undefined}>Preview</a>
          </Button>
          <Button asChild variant={shortsSelected ? "secondary" : "ghost"} className="w-full justify-start">
            <a href="#shorts" aria-current={shortsSelected ? "page" : undefined}>Shorts</a>
          </Button>
          <Button asChild variant={backupSelected ? "secondary" : "ghost"} className="w-full justify-start">
            <a href="#backup" aria-current={backupSelected ? "page" : undefined}>Backup</a>
          </Button>
          <Button asChild variant={systemSelected ? "secondary" : "ghost"} className="w-full justify-start">
            <a href="#system" aria-current={systemSelected ? "page" : undefined}>System &amp; Stop</a>
          </Button>
        </nav>
        <WorkflowActivity />
      </aside>
      <main hidden={step !== "#downloader"} aria-label="Download and prepare" className={workspaceClass}>
        <ChapterWorkflow />
      </main>
      <main hidden={!panelsSelected} aria-label="Panels" className={`${workspaceClass} h-[calc(100dvh-4rem)] sm:h-[calc(100dvh-4.5rem)]`}>
        <Panels active={panelsSelected} />
      </main>
      {splitSelected && (
        <main aria-label="Split Strip" className={`${workspaceClass} h-[calc(100dvh-4rem)] sm:h-[calc(100dvh-4.5rem)]`}>
          <div className="mb-3"><ChapterBatch section="split-strip" /></div>
          <SplitStrip />
        </main>
      )}
      {narrationSelected && (
        <main aria-label="Narration" className={workspaceClass}>
          <div className="mb-3"><ChapterBatch section="narration" /></div>
          <Narration />
        </main>
      )}
      {previewSelected && (
        <main aria-label="Preview" className={workspaceClass}>
          <div className="mb-3"><ChapterBatch section="preview" /></div>
          <RecapPreview />
        </main>
      )}
      {shortsSelected && (
        <main aria-label="Shorts" className={workspaceClass}>
          <div className="mb-4 grid grid-cols-3 gap-2" role="group" aria-label="Shorts workflow">
            <Button type="button" variant={shortsTab === "gemini-handoff" ? "secondary" : "outline"}
              className="h-auto min-h-9 whitespace-normal px-2 py-2 text-xs sm:text-sm"
              aria-pressed={shortsTab === "gemini-handoff"} onClick={() => setShortsTab("gemini-handoff")}>
              Gemini Handoff
            </Button>
            <Button type="button" variant={shortsTab === "enzo-audio" ? "secondary" : "outline"}
              className="h-auto min-h-9 whitespace-normal px-2 py-2 text-xs sm:text-sm"
              aria-pressed={shortsTab === "enzo-audio"} onClick={() => setShortsTab("enzo-audio")}>
              Enzo Audio
            </Button>
            <Button type="button" variant={shortsTab === "short-video" ? "secondary" : "outline"}
              className="h-auto min-h-9 whitespace-normal px-2 py-2 text-xs sm:text-sm"
              aria-pressed={shortsTab === "short-video"} onClick={() => setShortsTab("short-video")}>
              Short Video
            </Button>
          </div>
          <section hidden={shortsTab !== "gemini-handoff"} aria-label="Gemini Handoff">
            <GeminiHandoff />
          </section>
          <section hidden={shortsTab !== "enzo-audio"} aria-label="Enzo Audio">
            <EnzoAudio />
          </section>
          <section hidden={shortsTab !== "short-video"} aria-label="Short Video">
            <ShortVideo active={shortsTab === "short-video"} />
          </section>
        </main>
      )}
      {backupSelected && (
        <main aria-label="Backup" className={workspaceClass}>
          <div className="mb-3"><ChapterBatch section="backup" /></div>
          <Backup />
        </main>
      )}
      {systemSelected && <main aria-label="System and stop Bliss" className={workspaceClass}><SystemControl /></main>}
      {stitchSelected && (
        <main aria-label="Stitch" className={workspaceClass}>
          <div className="mb-3"><ChapterBatch section="stitch" /></div>
          <Stitch />
        </main>
      )}
    </>
  );
}

export function mountDownloader() {
  const root = createRoot(document.getElementById("app"));
  flushSync(() => root.render(<DownloaderLayout />));
}
