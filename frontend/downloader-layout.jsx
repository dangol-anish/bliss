import { useEffect, useState, useSyncExternalStore } from "react";
import { flushSync } from "react-dom";
import { createRoot } from "react-dom/client";
import { BookOpenText, Clapperboard, Download, PanelsTopLeft, Power, Radio } from "lucide-react";
import { Button } from "./ui/button";
import { ChapterBatch } from "./chapter-batch.jsx";
import { ChapterWorkflow } from "./chapter-workflow.jsx";
import {
  Sidebar,
  SidebarContent,
  SidebarFooter,
  SidebarGroup,
  SidebarHeader,
  SidebarMenu,
  SidebarMenuButton,
  SidebarMenuItem,
  SidebarProvider,
  SidebarSeparator,
  SidebarTrigger,
  useSidebar,
} from "./ui/sidebar.tsx";
import { Narration } from "./narration.jsx";
import { RecapPreview } from "./recap-preview.jsx";
import { Panels } from "./panels.jsx";
import { GeminiHandoff } from "./gemini-handoff.jsx";
import { EnzoAudio } from "./enzo-audio.jsx";
import { ShortVideo } from "./short-video.jsx";
import { WorkflowActivity } from "./workflow-activity.jsx";
import { SystemControl } from "./system-control.jsx";

const workspaceClass = "min-w-0 flex-1 px-1 py-4 sm:px-5 sm:py-6";

const primarySections = [
  { href: "#downloader", label: "Download & Prepare", icon: Download },
  { href: "#panels", label: "Panels", icon: PanelsTopLeft },
  { href: "#narration", label: "Narration", icon: Radio },
  { href: "#preview", label: "Preview", icon: Clapperboard },
  { href: "#shorts", label: "Shorts", icon: Clapperboard },
];

function subscribeToStep(callback) {
  window.addEventListener("hashchange", callback);
  return () => window.removeEventListener("hashchange", callback);
}

function currentStep() {
  const hash = window.location.hash;
  if (["#gemini-handoff", "#enzo-audio", "#short-video"].includes(hash)) return "#shorts";
  return ["#panels", "#narration", "#preview", "#shorts", "#system"].includes(hash) ? hash : "#downloader";
}

function WorkflowSidebar({ step }) {
  const { isMobile, setOpenMobile } = useSidebar();
  const systemSelected = step === "#system";
  const closeMobile = () => { if (isMobile) setOpenMobile(false); };

  return (
    <Sidebar collapsible="icon" variant="floating" aria-label="Bliss workflow navigation">
      <SidebarHeader>
        <SidebarMenu>
          <SidebarMenuItem>
            <SidebarMenuButton asChild size="lg" tooltip="Bliss" className="justify-center">
              <a href="#downloader" aria-label="Bliss — Download & Prepare" onClick={closeMobile}>
                <BookOpenText aria-hidden="true" />
                <span className="group-data-[collapsible=icon]:hidden">Bliss</span>
              </a>
            </SidebarMenuButton>
          </SidebarMenuItem>
        </SidebarMenu>
      </SidebarHeader>
      <SidebarContent>
        <SidebarGroup className="px-2 py-1">
          <SidebarMenu aria-label="Workflow">
            {primarySections.map(({ href, label, icon: Icon }) => {
              const active = step === href;
              return (
                <SidebarMenuItem key={href}>
                  <SidebarMenuButton asChild isActive={active} tooltip={label}
                    className="h-10 justify-center rounded-full data-[active=true]:bg-white data-[active=true]:text-neutral-950 data-[active=true]:hover:bg-white group-data-[collapsible=icon]:size-8!">
                    <a href={href} aria-label={label} aria-current={active ? "page" : undefined} onClick={closeMobile}>
                      <Icon aria-hidden="true" />
                      <span className="group-data-[collapsible=icon]:hidden">{label}</span>
                    </a>
                  </SidebarMenuButton>
                </SidebarMenuItem>
              );
            })}
          </SidebarMenu>
        </SidebarGroup>
        <div className="mt-auto"><WorkflowActivity /></div>
      </SidebarContent>
      <SidebarFooter className="gap-2">
        <SidebarSeparator />
        <SidebarMenu>
          <SidebarMenuItem>
            <SidebarMenuButton asChild isActive={systemSelected} tooltip="System & Stop"
              className="h-10 justify-center rounded-full data-[active=true]:bg-white data-[active=true]:text-neutral-950 data-[active=true]:hover:bg-white group-data-[collapsible=icon]:size-8!">
              <a href="#system" aria-label="System & Stop" aria-current={systemSelected ? "page" : undefined} onClick={closeMobile}>
                <Power aria-hidden="true" />
                <span className="group-data-[collapsible=icon]:hidden">System &amp; Stop</span>
              </a>
            </SidebarMenuButton>
          </SidebarMenuItem>
        </SidebarMenu>
      </SidebarFooter>
    </Sidebar>
  );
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
      "#narration": "Narration",
      "#preview": "Preview",
      "#shorts": "Shorts",
      "#system": "System & Stop",
    };
    document.title = `${pageNames[step] || "Downloader"} | Bliss`;
  }, [step]);
  const panelsSelected = step === "#panels";
  const previewSelected = step === "#preview";
  const narrationSelected = step === "#narration";
  const shortsSelected = step === "#shorts";
  const systemSelected = step === "#system";

  return (
    <SidebarProvider defaultOpen={false} className={step === "#downloader"
      ? "min-h-0 h-[calc(100dvh-1rem)] sm:h-[calc(100dvh-1.5rem)]"
      : "min-h-dvh"}>
      <WorkflowSidebar step={step} />
      <div className="flex min-h-0 min-w-0 flex-1 flex-col">
        <header className="flex h-10 shrink-0 items-center px-1 md:hidden">
          <SidebarTrigger aria-label="Open workflow navigation" />
        </header>
      <main hidden={step !== "#downloader"} aria-label="Download and prepare" className={`${workspaceClass} flex flex-col`}>
        <ChapterWorkflow />
      </main>
      <main hidden={!panelsSelected} aria-label="Panels" className={`${workspaceClass} h-[calc(100dvh-4rem)] sm:h-[calc(100dvh-4.5rem)]`}>
        <Panels active={panelsSelected} />
      </main>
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
      {systemSelected && <main aria-label="System and stop Bliss" className={workspaceClass}><SystemControl /></main>}
      </div>
    </SidebarProvider>
  );
}

export function mountDownloader() {
  const root = createRoot(document.getElementById("app"));
  flushSync(() => root.render(<DownloaderLayout />));
}
