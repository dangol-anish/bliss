export async function batchRequest(path, body, signal) {
  const response = await fetch(path, {
    cache: "no-store",
    ...(body === undefined ? {} : {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    }),
    signal,
  });
  if (response.status === 204) return null;
  const result = await response.json();
  if (!response.ok) {
    const error = new Error(typeof result.detail === "string" ? result.detail : "Check the selection and settings.");
    error.status = response.status;
    throw error;
  }
  return result;
}

const wait = ms => new Promise(resolve => setTimeout(resolve, ms));

async function waitForPreviewConflict(item, report, stopped) {
  const catalog = await batchRequest("/api/preview/series");
  const chapters = catalog.find(entry => entry.name === item.series)?.chapters ?? [];
  const start = chapters.indexOf(item.chapter);
  const end = chapters.indexOf(item.end_chapter || item.chapter);
  const overlaps = operation => {
    if (operation.stage !== "preview" || operation.series !== item.series) return false;
    const otherStart = chapters.indexOf(operation.chapter);
    const otherEnd = chapters.indexOf(operation.end_chapter || operation.chapter);
    if (start < 0 || end < start || otherStart < 0 || otherEnd < otherStart) return true;
    return otherStart <= end && start <= otherEnd;
  };

  while (!stopped()) {
    const active = await batchRequest("/api/workflow/active");
    const conflicts = active.filter(overlaps);
    if (!conflicts.length) return true;
    const conflict = conflicts[0];
    const percent = Number.isInteger(conflict.percent) ? ` (${conflict.percent}%)` : "";
    report(`Waiting for ${conflict.chapter || "the current"} preview to finish${percent}`);
    await wait(1000);
  }
  return false;
}

async function ensureBatchPreview(item, details, report, stopped) {
  const query = new URLSearchParams(item);
  let current = details;
  while (!stopped()) {
    if (current.ready) return current;
    try {
      await runWithProgress("/api/preview/generate", { ...item, key: current.key }, "/api/preview/progress", report);
      return current;
    } catch (error) {
      if (error.status !== 409 || !/^Cannot start rendering a preview; .* is using .+\.$/i.test(error.message)) throw error;
      if (!await waitForPreviewConflict(item, report, stopped)) return null;
      current = await batchRequest(`/api/preview/chapter?${query}`);
    }
  }
  return null;
}

export async function runWithProgress(path, payload, progressPath, report) {
  const progress_id = crypto.randomUUID();
  const controller = new AbortController();
  let timer;
  async function poll() {
    try {
      const { percent } = await batchRequest(`${progressPath}/${progress_id}`, undefined, controller.signal);
      if (!controller.signal.aborted && Number.isInteger(percent)) report(percent);
    } catch {
      // The operation reports its own failures.
    } finally {
      if (!controller.signal.aborted) timer = setTimeout(poll, 750);
    }
  }
  timer = setTimeout(poll, 400);
  try {
    return await batchRequest(path, { ...payload, progress_id });
  } finally {
    controller.abort();
    clearTimeout(timer);
  }
}

export const batchSections = {
  stitch: { catalog: "stitch", actions: [["renumber", "Renumber"], ["create", "Stitch"]] },
  panels: { catalog: "panels", actions: [["detect", "Detect Panels"]], perChapter: true },
  "split-strip": { catalog: "split", actions: [["split", "Split & Save"]], perChapter: true },
  narration: { catalog: "narration", actions: [["narrate", "Start Narration"]], perChapter: true },
  preview: { catalog: "preview", actions: [["render", "Render Previews"]] },
  backup: { catalog: "stitch", actions: [["backup", "Move to Backup"]] },
};

export async function runBatchItem(action, item, settings, report, stopped) {
  const query = new URLSearchParams(item);
  switch (action) {
    case "renumber":
      await batchRequest("/api/stitch/renumber", item);
      return;
    case "create":
      await runWithProgress("/api/stitch/create", item, "/api/stitch/progress", report);
      return;
    case "detect": {
      const document = await batchRequest(`/api/panels/chapter?${query}`);
      await runWithProgress("/api/panels/detect", { ...item, source: document.source }, "/api/panels/progress", report);
      return;
    }
    case "split": {
      const payload = { ...item, ...settings };
      const plan = await batchRequest("/api/split/preview", payload);
      if (!stopped()) await batchRequest("/api/split/save", { ...payload, preview_id: plan.id });
      return;
    }
    case "render": {
      let details = await batchRequest(`/api/preview/chapter?${query}`);
      if (stopped()) return;
      details = await ensureBatchPreview(item, details, report, stopped);
      if (!details || stopped()) return;
      query.set("preview", details.key);
      return { watch: `/?${query}#preview`, download: `/api/preview/video/${details.key}?${new URLSearchParams(item)}&download=true` };
    }
    case "narrate": {
      const details = await batchRequest(`/api/narration/chapter?${query}`);
      if (details.accepted || stopped()) return;
      const selection = { ...item, key: details.key, revision: details.revision };
      await batchRequest("/api/narration/start", {
        ...selection, retry: details.submitted, review: settings.reviewChapters,
      });
      while (true) {
        if (stopped()) {
          await batchRequest("/api/narration/stop", {});
          return;
        }
        const job = await batchRequest("/api/narration/job");
        if (job?.key !== details.key) throw new Error("The narration job changed. Check Narration.");
        if (!job.running) {
          if (job.status === "complete") return;
          if (job.status === "review") {
            query.set("revision", details.revision);
            const draft = await batchRequest(`/api/narration/chapter?${query}`);
            if (draft.key !== details.key || !draft.script) throw new Error("The narration draft changed.");
            return { review: { selection, script: draft.script } };
          }
          const error = new Error(job.message || "Narration paused.");
          error.alertPlayed = job.status === "paused";
          throw error;
        }
        report(100 * job.completed / job.total);
        await new Promise(resolve => setTimeout(resolve, 1000));
      }
    }
  }
}
