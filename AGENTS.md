# Working on Bliss

**Mandatory first step.** Read this file in full at the start of every task about Bliss, including read-only questions and reviews. Make it your first project action, before listing files, checking Git status, searching, reading other project material, running commands against the project, or delegating work. If you cannot read it, stop and report the blocker before proceeding.

## Rule 1. Always work with intent

- Before every read, search, write, edit, or command, know what question it answers or what part of the requested outcome it advances. If you cannot name a purpose, skip the action.
- Establish what the user wants to accomplish before choosing how to implement it. Consult relevant existing code, docs, tests, and available tools to resolve uncertainty. If the evidence challenges the proposed approach, explain the issue and ask a focused question when the answer would materially change the behavior, scope, or design.
- Check whether existing code already solves the problem or can be extended simply. Add code, abstractions, files, or dependencies only when they serve the requested outcome and have a clear use. Leave unrelated cleanup for a separate request.
- Before calling the work complete, review each change against the intended outcome and remove any additions from your own work that serve no purpose.

## Rule 2. Does the design match?

- For every new feature or edit, look at how Bliss already handles comparable work. Match the relevant architecture, interfaces, data formats, and interaction patterns. For UI changes, also match the existing components and visual styling.
- **Use shadcn/ui exclusively for user-facing UI components.** Reuse the shadcn/ui components in `frontend/ui` and compose them to build workflow screens. Do not create homemade controls, visual primitives, or a competing custom component system. If a needed component is missing, use its shadcn/ui implementation and required primitives rather than designing a custom substitute.
- Before departing from an established pattern, identify what it cannot support and explain why the requested outcome requires a different design. If the departure would materially change the system's design or expand the scope, discuss it with the user before implementing it.
- Before finishing, compare the result with the existing design and verify that any departure has a clear reason.

## Rule 3. Verify it actually works

- Before saying the work is done, test the changed workflow through the entry point people actually use. Follow it far enough to observe the expected result, including any saved output or downstream behavior the change affects.
- Use builds and focused tests to supplement the workflow check. In the final response, say what you verified and what you could not verify. For each gap, state which step or result remains unverified and why.

## Rule 4. Finish the work

- Keep working until every part of the request is complete or a specific blocker prevents further progress. Try available ways around blockers and finish independent work.
- For a cleanup audit, review the source line by line and trace what uses each candidate before removing it. Test affected visible workflows in the browser. Report each check you could not complete and why.
- Before answering, ask yourself three times, “Does this match what the user asked me to do?” Check the scope on the first pass, the actual changes on the second, and the verification evidence on the third. Fix any gap you can before answering.

## Project overview

Bliss is a local macOS and Windows app for making manhwa recaps. Its chapter workflow downloads and stitches images, reviews panel geometry, saves crops, and uses those crops for narration, previews, and Shorts.

## Setup and launch

- Use Python 3.11 and `uv sync --locked` for the backend. Use `npm ci` and `npm run build` for the frontend.
- Run `uv run --locked uvicorn main:app --host 127.0.0.1 --port 8000` from the repo root and open `http://127.0.0.1:8000/`.
- FFmpeg and ffprobe are needed for video work. Panel detection needs `uv sync --locked --extra detection` and local model files. See `README.md` for model placement, Windows CUDA setup, and browser extension pairing.

## Where to make changes

- `main.py` serves the frontend and wires the FastAPI routes. Chapter processing lives in `downloader.py`, `renumber.py`, `image_stitch.py`, `panel_detection.py`, `panel_review.py`, and `strip_split.py`. Check `chapter_operations.py` and `workflow_activity.py` when changing job coordination or status reporting.
- `frontend/index.html` hosts the UI and `frontend/downloader.js` is the esbuild entry point. Feature components live under `frontend/`. Reuse the controls in `frontend/ui/` and the request helpers in `frontend/api.js`.
- `narration.py`, `studio_bridge.py`, and `browser-extension/` implement the AI Studio integration. Check both sides of the bridge and `browser-extension/narration-schema.json` when changing payloads. Rendering entry points include `recap_preview.py` and `short_video.py`.
- `desktop.py` handles platform-specific desktop actions. Preserve support for both macOS and Windows when changing paths, launchers, or subprocess calls.

## Workflow and local data

- Preserve the ordering and identifiers consumed by downstream stages. Chapter range positions are one-based. Panel IDs follow reading order from top to bottom, with left-to-right ordering for boxes at the same height. See `EDITOR_KEYS.md` for panel editor shortcuts.
- When changing workflow state or saved formats, verify that an existing chapter can still reopen and continue. For changes to background jobs, check how success, failure, and cancellation release active-job state and appear in the UI.
- Keep downloaded chapters, crops, renders, model weights, and generated frontend assets out of commits. Use disposable chapter data for checks that write files, and point `BLISS_STORY_LIBRARY` at a temporary directory when exercising narration persistence.

## Verify changes

- Run `npm run build` for frontend changes. Run `node --test frontend/*.test.mjs` for panel keyboard or snapping changes.
- Choose a backend check that exercises the affected route or processing stage. Use an existing saved chapter or a disposable fixture to check compatibility with saved data. Exercise model-backed detection, browser pairing, or rendering when the change touches that integration and the required local dependencies are available.
