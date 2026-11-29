import { ConfirmAction } from "./ui/confirm-action";
import { useEffect, useMemo, useRef, useState } from "react";
import { downloadVideo, VideoDownloadFolder } from "./video-download.jsx";
import { Button } from "./ui/button";
import { Download, Play, Trash2 } from "lucide-react";
import { ShortsCard, ShortsIcon, ShortsSelect, shortsColumns } from "./shorts-layout.jsx";
import { SelectItem } from "./ui/select";
import { toast } from "./notifications.js";
import { apiRequest } from "./api.js";

const draftKey = "bliss.geminiHandoff.draft.v2";

function request(path, options = {}) {
  return apiRequest(path, options, "Bliss could not complete the Short video request.");
}

function readShorts() {
  try {
    const saved = JSON.parse(localStorage.getItem(draftKey) || "null");
    const value = JSON.parse(saved?.validatedJson || "null");
    if (typeof value?.series !== "string" || !Array.isArray(value.shorts)) return [];
    return value.shorts.map((short, index) => ({
      index,
      series: value.series,
      title: short.title,
      beats: short.beats,
    })).filter(short => typeof short.title === "string" && Array.isArray(short.beats));
  } catch {
    return [];
  }
}

export function ShortVideo({ active }) {
  const [shorts, setShorts] = useState(readShorts);
  const [audioFiles, setAudioFiles] = useState([]);
  const watchId = new URLSearchParams(window.location.search).get("short") ?? "";
  const [playbackError, setPlaybackError] = useState(false);
  const deleteTrigger = useRef(null);
  const [deletion, setDeletion] = useState(null);
  const [videos, setVideos] = useState([]);
  const [selectedAudio, setSelectedAudio] = useState("");
  const [busy, setBusy] = useState(false);

  async function refresh() {
    try {
      const [audio, rendered] = await Promise.all([
        request("/api/enzo-audio/files"), request("/api/short-video/files"),
      ]);
      setAudioFiles(audio);
      setVideos(rendered);
    } catch (error) {
      toast.error("Could not load Short video files", { description: error.message });
    }
  }

  useEffect(() => {
    const update = () => setShorts(readShorts());
    window.addEventListener("bliss:gemini-handoff-updated", update);
    window.addEventListener("storage", update);
    return () => {
      window.removeEventListener("bliss:gemini-handoff-updated", update);
      window.removeEventListener("storage", update);
    };
  }, []);

  useEffect(() => {
    if (active) {
      setShorts(readShorts());
      refresh();
    }
    if (!active) return;
    function refreshCompleted(event) {
      if (event.detail === "short-video") refresh();
    }
    window.addEventListener("bliss-batch-complete", refreshCompleted);
    return () => window.removeEventListener("bliss-batch-complete", refreshCompleted);
  }, [active]);

  const matches = useMemo(() => audioFiles.flatMap(audio => {
    const short = shorts.find(item => item.series === audio.series && item.title === audio.title);
    return short ? [{ audio, short }] : [];
  }), [audioFiles, shorts]);
  const selected = matches.find(item => item.audio.id === selectedAudio) || matches[0];

  async function create() {
    if (!selected || busy) return;
    setBusy(true);
    try {
      const video = await request("/api/short-video/render", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          audio_id: selected.audio.id,
          series: selected.short.series,
          title: selected.short.title,
          beats: selected.short.beats,
        }),
      });
      await refresh();
      toast.success("Short video is ready", { description: `${video.duration_seconds}s · 1080 × 1920` });
    } catch (error) {
      toast.error("Could not create the Short video", { description: error.message });
    } finally {
      setBusy(false);
    }
  }

  async function removeVideo(video) {
    try {
      await request(`/api/short-video/file/${video.id}`, { method: "DELETE" });
      setVideos(current => current.filter(item => item.id !== video.id));
      toast.success("Short video deleted");
    } catch (error) {
      toast.error("Could not delete Short video", { description: error.message });
    }
  }

  const watched = videos.find(video => video.id === watchId);

  return <div className="grid gap-3">
    <div className={shortsColumns}>
      <ShortsCard title="Short and voiceover">
        {matches.length ? <ShortsSelect id="short-video-audio" label="Saved voiceover" value={selected?.audio.id || ""}
          disabled={busy} onValueChange={setSelectedAudio}>
          {matches.map(({ audio }) => <SelectItem key={audio.id} value={audio.id}>{audio.series} · {audio.title}</SelectItem>)}
        </ShortsSelect> : <p className="text-sm text-muted-foreground">Generate a voiceover for the validated Short in Enzo Audio first.</p>}
      </ShortsCard>
      <ShortsCard title="Render">
        <Button disabled={!selected || busy} onClick={create}>{busy ? "Rendering…" : "Create Short Video"}</Button>
        <VideoDownloadFolder />
      </ShortsCard>
    </div>

    {watched && <ShortsCard title={`${watched.series} · ${watched.title}`}>
      <video aria-label={watched.title} className="mx-auto max-h-[72dvh] max-w-full rounded-md bg-black"
        src={`/api/short-video/file/${watched.id}`} controls playsInline preload="metadata"
        onError={() => setPlaybackError(true)} />
      {playbackError && <p role="alert" className="text-sm text-muted-foreground">Could not open the saved Short.</p>}
    </ShortsCard>}

    {videos.length > 0 && <ShortsCard title="Completed videos">
      <ul className="divide-y divide-white/10">
        {videos.map(video => {
          const url = `/api/short-video/file/${video.id}`;
          const filename = `${video.series} - ${video.title}.mp4`;
          return <li key={video.id} className="flex items-center justify-between gap-3 py-3 first:pt-0 last:pb-0">
            <div className="min-w-0">
              <p className="break-words text-sm font-medium">{video.series} · {video.title}</p>
              <p className="text-xs text-muted-foreground">{video.duration_seconds}s · 1080 × 1920</p>
            </div>
            <div className="flex shrink-0 gap-2">
              <ShortsIcon label={`Watch ${video.title}`} icon={Play} href={`/?short=${encodeURIComponent(video.id)}#shorts`} external />
              <ShortsIcon label={`Download ${video.title}`} icon={Download} href={`${url}?download=true`} download={filename}
                onClick={event => downloadVideo(event, filename)} />
              <ShortsIcon label={`Delete ${video.title}`} icon={Trash2} danger onClick={event => { deleteTrigger.current = event.currentTarget; setDeletion(video); }} />
            </div>
          </li>;
        })}
      </ul>
    </ShortsCard>}
    <ConfirmAction returnFocus={deleteTrigger} confirmLabel="Delete" open={!!deletion} onClose={() => setDeletion(null)}
      title="Delete Short video?" description={`“${deletion?.title}” will be permanently deleted from Bliss.`}
      onConfirm={() => deletion && removeVideo(deletion)} />
  </div>;
}
