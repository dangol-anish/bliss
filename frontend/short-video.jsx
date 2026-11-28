import { useEffect, useMemo, useState } from "react";
import { Button } from "./ui/button";
import { Label } from "./ui/label";
import { NativeSelect } from "./ui/native-select";
import { toast } from "./notifications.js";
import { apiRequest } from "./api.js";

const draftKey = "bliss.geminiHandoff.draft.v2";
const fieldClass = "h-9 w-full rounded-md border border-input bg-background px-3 text-sm";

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

  return <section className="grid max-w-4xl gap-4">
    <header className="grid gap-1">
      <h1 className="text-lg font-semibold">Short Video</h1>
      <p className="text-sm text-muted-foreground">Create a vertical MP4 from a saved Enzo WAV and the selected Gemini Short’s panel cues. Bliss keeps the audio and renders the saved chapter panels locally.</p>
    </header>

    <section className="grid gap-3 rounded-lg border border-white/10 p-3">
      <h2 className="text-sm font-medium">Create from saved files</h2>
      {matches.length === 0 ? <p className="text-sm text-muted-foreground">
        Finish Gemini Handoff and generate Enzo Audio for the same Short first. Its validated script and matching WAV will appear here.
      </p> : <>
        <div className="grid gap-2">
          <Label htmlFor="short-video-audio">Short and Enzo voiceover</Label>
          <NativeSelect id="short-video-audio" className={`${fieldClass} pr-8`} value={selected?.audio.id || ""}
            disabled={busy} onChange={event => setSelectedAudio(event.target.value)}>
            {matches.map(({ audio }) => <option key={audio.id} value={audio.id}>
              {audio.series} · {audio.title} · {audio.duration_seconds}s
            </option>)}
          </NativeSelect>
        </div>
        {selected && <>
          <p className="text-sm text-muted-foreground">Uses {selected.short.beats.reduce((sum, beat) => sum + (beat.shots?.length || 0), 0)} panel cues from the validated Short and its {selected.audio.duration_seconds}s Enzo WAV. Removes dead-air pauses, then rebuilds panel and caption timing to match the tightened voice. The voice and music share 1.1× tempo. Music is mixed at 10% volume, ducked under speech, faded at the ends, and trimmed to the video duration. Captions show one word at a time in bold yellow with a thick black outline, centered at 50% height. Panel changes follow spoken cues as instant cuts; brief timing overruns are corrected automatically, while longer natural pauses keep their narration timing. Small panels use a blurred fill, and the camera zooms during each hold. The Unlimited Manhwa watermark stays on screen.</p>
          <Button className="w-fit" disabled={busy} onClick={create}>{busy ? "Rendering Short video…" : "Create Short Video"}</Button>
        </>}
      </>}
    </section>

    {videos.length > 0 && <section className="grid gap-3 border-t border-white/10 pt-4">
      <h2 className="text-sm font-medium">Created videos</h2>
      {videos.map(video => <article key={video.id} className="grid gap-3 rounded-lg border border-white/10 p-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <p className="font-medium">{video.series} · {video.title}</p>
            <p className="text-sm text-muted-foreground">{video.duration_seconds}s at {video.playback_speed || 1}× · 1080 × 1920 · {video.panels} panels</p>
            {video.background_music && <p className="text-xs text-muted-foreground">{video.background_music} · loops as needed · {Math.round(video.background_music_volume * 100)}% volume · {video.background_music_speed}× tempo · ducked under voice</p>}
            {video.silence_removed_seconds !== undefined && <p className="text-xs text-muted-foreground">Removed {video.silence_removed_seconds}s of dead air from the voiceover</p>}
            {video.captions && <p className="text-xs text-muted-foreground">Word captions · bold bright yellow · one word, no punctuation · 50% height · {video.caption_sync_method === "whisper_word_timing" ? "Whisper synced" : "estimated timing"}</p>}
            <p className="text-xs text-muted-foreground">
              {video.sync_method === "whisper_tiny_word_timestamps"
                ? "Whisper word timing · panel changes follow the spoken cue"
                : video.sync_method === "beat_timestamp_lead_v1"
                  ? "Earlier sync · beat timestamp estimate with a 0.65-second lead"
                  : video.sync_method === "beat_timestamp_estimate"
                    ? "Beat timestamp estimate · Whisper word timing unavailable"
                    : "Earlier sync · estimated from narration length"}
            </p>
            {video.motion_method === "continuous_centered_zoom_with_spoken_cue_timing" && <p className="text-xs text-muted-foreground">Continuous zoom · instant cue cuts · longest hold {video.max_panel_seconds}s</p>}
          </div>
          <Button variant="outline" size="sm" asChild><a href={`/api/short-video/file/${video.id}?download=true`}>Download MP4</a></Button>
        </div>
        <video className="max-h-[70dvh] w-auto max-w-full rounded-md bg-black" controls preload="metadata" src={`/api/short-video/file/${video.id}`} />
      </article>)}
    </section>}
  </section>;
}
