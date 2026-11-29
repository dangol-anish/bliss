import { useEffect, useState } from "react";
import { apiRequest } from "./api";
import { Button } from "./ui/button";
import { toast } from "./notifications";

const preferenceEndpoint = "/api/video-downloads/folder";

export function VideoDownloadFolder() {
  const [folder, setFolder] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    const controller = new AbortController();
    function refresh() {
      apiRequest(preferenceEndpoint, { signal: controller.signal }).then(result => {
        if (!controller.signal.aborted) setFolder(result.folder);
      }).catch(() => {});
    }
    refresh();
    window.addEventListener("bliss-video-folder-changed", refresh);
    return () => {
      controller.abort();
      window.removeEventListener("bliss-video-folder-changed", refresh);
    };
  }, []);

  async function choose() {
    setBusy(true);
    try {
      const result = await apiRequest(preferenceEndpoint, { method: "POST" });
      setFolder(result.folder);
      window.dispatchEvent(new Event("bliss-video-folder-changed"));
    } catch (error) {
      toast.error(error.message);
    } finally {
      setBusy(false);
    }
  }

  return <div className="grid min-w-0 gap-1">
    <Button type="button" variant="outline" disabled={busy} onClick={choose}>
      {folder ? "Change video download folder" : "Choose video download folder"}
    </Button>
    {folder && <span className="truncate text-xs text-muted-foreground" title={folder}>{folder}</span>}
  </div>;
}

export async function downloadVideo(event, filename) {
  if (event.defaultPrevented || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;

  event.preventDefault();
  const url = event.currentTarget.href;
  try {
    const { name } = await apiRequest(url, { method: "POST" });
    if (name) {
      toast.success(`Saved ${name}`);
    } else {
      const link = document.createElement("a");
      link.href = url;
      link.download = filename;
      link.click();
    }
  } catch (error) {
    toast.error("Could not save the video", { description: error.message });
  }
}
