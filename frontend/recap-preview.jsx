import { Download, Play } from "lucide-react";
import { createPortal } from "react-dom";
import { useState } from "react";
import { ChapterBatch } from "./chapter-batch.jsx";
import { Button } from "./ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "./ui/card";
import { downloadVideo, VideoDownloadFolder } from "./video-download.jsx";
import { Separator } from "./ui/separator";

import { Tooltip, TooltipContent, TooltipTrigger } from "./ui/tooltip";

function previewFilename({ series, chapter, end_chapter: endChapter }) {
  const range = endChapter && endChapter !== chapter ? `${chapter} to ${endChapter}` : chapter;
  return `${series} - ${range}.mp4`;
}

function PreviewResults({ results }) {
  return (
    <Card className="min-w-0 gap-0 border-0 bg-neutral-950/50 py-0 text-foreground shadow-none">
      <CardHeader className="gap-1 px-4 py-4">
        <CardTitle className="text-base">Completed previews</CardTitle>
      </CardHeader>
      <Separator />
      <CardContent className="px-4 py-1">
        <ul className="divide-y divide-white/10">
          {results.map(item => (
            <li key={item.watch} className="flex items-center justify-between gap-3 py-3">
              <span className="min-w-0 break-words text-sm font-medium">{item.label}</span>
              <div className="flex shrink-0 gap-2">
                <Tooltip>
                  <TooltipTrigger asChild>
                    <Button asChild size="icon" variant="outline">
                      <a href={item.watch} target="_blank" rel="noreferrer" aria-label={`Watch ${item.label}`}>
                        <Play aria-hidden="true" />
                      </a>
                    </Button>
                  </TooltipTrigger>
                  <TooltipContent>Watch preview</TooltipContent>
                </Tooltip>
                <Tooltip>
                  <TooltipTrigger asChild>
                    <Button asChild size="icon" variant="outline">
                      <a href={item.download} download={previewFilename(item)} onClick={event => downloadVideo(event, previewFilename(item))} aria-label={`Download ${item.label}`}>
                        <Download aria-hidden="true" />
                      </a>
                    </Button>
                  </TooltipTrigger>
                  <TooltipContent>Download preview</TooltipContent>
                </Tooltip>
              </div>
            </li>
          ))}
        </ul>
      </CardContent>
    </Card>
  );
}

export function RecapPreview() {
  const [startActionsTarget, setStartActionsTarget] = useState(null);
  const [resultsTarget, setResultsTarget] = useState(null);
  const [playbackError, setPlaybackError] = useState(false);
  const params = new URLSearchParams(window.location.search);
  const key = params.get("preview") ?? "";
  const series = params.get("series");
  const chapter = params.get("chapter");
  const query = new URLSearchParams({
    series: series ?? "", chapter: chapter ?? "", end_chapter: params.get("end_chapter") ?? chapter ?? "",
  });
  const video = /^[a-f0-9]{64}$/.test(key) && series && chapter
    ? `/api/preview/video/${key}?${query}`
    : "";

  return (
    <section className="grid content-start gap-3">
      <h1 className="text-xl font-semibold leading-tight">Preview</h1>
      <div className="grid min-w-0 items-start gap-3 xl:grid-cols-[minmax(0,1.65fr)_minmax(18rem,0.85fr)]">
        <ChapterBatch section="preview" inline startActionsTarget={startActionsTarget}
          renderResults={results => resultsTarget && createPortal(<PreviewResults results={results} />, resultsTarget)} />
        <Card className="min-w-0 gap-0 border-0 bg-neutral-950/50 py-0 text-foreground shadow-none">
          <CardHeader className="gap-1 px-4 py-4">
            <CardTitle className="text-base">Render</CardTitle>
          </CardHeader>
          <Separator />
          <CardContent className="grid gap-2 p-4">
            <div ref={setStartActionsTarget} />
            <VideoDownloadFolder />
            {video && <Button asChild variant="outline"><a href={`${video}&download=true`} download={previewFilename(Object.fromEntries(query))} onClick={event => downloadVideo(event, previewFilename(Object.fromEntries(query)))}>Download preview</a></Button>}
          </CardContent>
        </Card>
      </div>
      <div ref={setResultsTarget} className="empty:hidden" />
      {video && (
        <video src={video} controls playsInline preload="metadata"
          className="aspect-video max-h-[72dvh] w-full rounded-md bg-black"
          onError={() => setPlaybackError(true)} />
      )}
      {playbackError && <p role="alert" className="text-sm text-muted-foreground">Could not open the saved preview.</p>}
    </section>
  );
}
