import { useSyncExternalStore } from "react";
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
import { Shorts } from "./shorts.jsx";
import { Stitch } from "./stitch.jsx";
import { WorkflowActivity } from "./workflow-activity.jsx";

const workspaceClass = "min-w-0 flex-1 px-1 py-4 sm:px-5 sm:py-6";

function subscribeToStep(callback) {
  window.addEventListener("hashchange", callback);
  return () => window.removeEventListener("hashchange", callback);
}

function currentStep() {
  const hash = window.location.hash;
  return ["#stitch", "#panels", "#split-strip", "#narration", "#preview", "#shorts", "#backup"].includes(hash) ? hash : "#downloader";
}

function DownloaderLayout() {
  const step = useSyncExternalStore(subscribeToStep, currentStep);
  const stitchSelected = step === "#stitch";
  const panelsSelected = step === "#panels";
  const previewSelected = step === "#preview";
  const narrationSelected = step === "#narration";
  const shortsSelected = step === "#shorts";
  const backupSelected = step === "#backup";
  const splitSelected = step === "#split-strip";

  return (
    <>
      <aside className="w-32 shrink-0 rounded-2xl border border-white/10 bg-neutral-950/90 p-2 backdrop-blur-xl sm:w-48 sm:p-3">
        <div className="px-2.5 py-3 text-sm font-semibold">Bliss</div>
        <nav aria-label="Workflow" className="grid gap-1">
          <Button asChild variant={step === "#downloader" ? "secondary" : "ghost"} className="w-full justify-start">
            <a href="#downloader" aria-current={step === "#downloader" ? "page" : undefined}>Download &amp; Prepare</a>
          </Button>
          <Button asChild variant={stitchSelected ? "secondary" : "ghost"} className="w-full justify-start">
            <a href="#stitch" aria-current={stitchSelected ? "page" : undefined}>Stitch</a>
          </Button>
          <Button asChild variant={panelsSelected ? "secondary" : "ghost"} className="w-full justify-start">
            <a href="#panels" aria-current={panelsSelected ? "page" : undefined}>Panels</a>
          </Button>
          <Button asChild variant={splitSelected ? "secondary" : "ghost"} className="w-full justify-start">
            <a href="#split-strip" aria-current={splitSelected ? "page" : undefined}>Split Strip</a>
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
      {shortsSelected && <main aria-label="Shorts" className={workspaceClass}><Shorts /></main>}
      {backupSelected && (
        <main aria-label="Backup" className={workspaceClass}>
          <div className="mb-3"><ChapterBatch section="backup" /></div>
          <Backup />
        </main>
      )}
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
