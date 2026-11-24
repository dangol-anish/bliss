"""Build and validate text-only Gemini Shorts handoffs from saved narration."""
import json
import math
import re
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

import narration
import studio_bridge

ROOT = Path(__file__).resolve().parent
PLAN_PROMPT = ROOT / "prompts/gemini_short_plan.md"
SCRIPT_PROMPT = ROOT / "prompts/gemini_short_script.md"
POLISH_PROMPT = ROOT / "prompts/gemini_short_polish_format.md"
SCHEMA = ROOT / "prompts/gemini_short_handoff.schema.json"
router = APIRouter(prefix="/api/gemini-handoff")
MAX_CHAPTERS = 50
MAX_RESPONSE_CHARS = 200_000
GENERIC_ROLE_WORDS = {
    "a", "an", "assassin", "aunt", "baron", "bishop", "boss", "brother", "captain", "chief",
    "commander", "count", "countess", "demon", "doctor", "duke", "elder", "emperor", "empress",
    "father", "fiance", "friend", "general", "grace", "guard", "guildmaster", "healer", "hero", "her",
    "highness", "his", "husband", "hunter", "king", "knight", "lady", "ladyship", "leader", "lord",
    "lordship", "maid", "majesty", "master", "mentor", "mercenary", "mother", "my", "noble", "of", "old",
    "our", "priest", "prince", "princess", "queen", "regressor", "saint",
    "servant", "shepherd", "sister", "soldier", "sorcerer", "squire", "student", "sword", "teacher",
    "the", "their", "thief", "uncle", "villain", "warrior", "wife", "wizard", "witch", "your", "young",
}


class SourceRequest(BaseModel):
    series: str = Field(min_length=1, max_length=300)
    chapters: list[str] = Field(min_length=1, max_length=MAX_CHAPTERS)
    short_count: int = Field(ge=1, le=3)
    chapters_per_short: int = Field(default=3, ge=1, le=MAX_CHAPTERS)
    transcript_folder: str = Field(default="reference_transcripts/", max_length=2048)


class ValidateRequest(SourceRequest):
    response: str = Field(min_length=1, max_length=MAX_RESPONSE_CHARS)


def _source(downloads: Path, request: SourceRequest):
    if len(set(request.chapters)) != len(request.chapters):
        raise ValueError("Choose each chapter only once.")

    chapters = []
    references = []
    reference_order = {}
    character_labels = {}
    for chapter_name in request.chapters:
        selected = narration.accepted_selection(downloads, request.series, chapter_name)
        source_beats = []
        summaries = []
        cast = {}
        for reply in selected["replies"]:
            summary = reply.get("chapter_summary", "").strip()
            if summary and summary not in summaries:
                summaries.append(summary)
            for person in reply.get("cast", []):
                name = person.get("name", "").strip()
                if name:
                    audience_label = person.get("role", "").strip()
                    identity_words = {
                        word for word in re.findall(r"[a-z0-9]+", name.casefold())
                        if word not in GENERIC_ROLE_WORDS
                    }
                    if identity_words:
                        character_labels[name] = audience_label
                    for alias in person.get("aliases", []):
                        if isinstance(alias, str) and alias.strip():
                            alias_words = set(re.findall(r"[a-z0-9]+", alias.casefold()))
                            if identity_words.intersection(alias_words):
                                character_labels[alias.strip()] = audience_label
                    cast[name.casefold()] = {
                        "source_name": name,
                        "audience_label": audience_label,
                        "aliases": person.get("aliases", []),
                    }
            for beat in reply.get("beats", []):
                text = beat.get("narration", "").strip()
                if not text:
                    continue
                source_anchors = []
                for anchor in beat.get("anchors", []):
                    panel_id = anchor.get("panel_id", "")
                    phrase = anchor.get("phrase", "")
                    if panel_id not in beat.get("panel_ids", []) or not phrase or text.count(phrase) != 1:
                        continue
                    ref = {"chapter": chapter_name, "panel_id": panel_id}
                    source_anchors.append({**ref, "source_cue": phrase})
                    if (chapter_name, panel_id) not in reference_order:
                        reference_order[(chapter_name, panel_id)] = len(references)
                        references.append(ref)
                if source_anchors:
                    source_beats.append({"narration": text, "panel_references": source_anchors})

        if not source_beats:
            raise ValueError(f"{chapter_name} has no saved narration with usable panel cues. Finish Narration first.")
        chapters.append({
            "chapter": chapter_name,
            "summary": summaries[-1] if summaries else "",
            "cast_notes": list(cast.values()),
            "source_beats": source_beats,
        })

    return {"series": request.series, "chapters": chapters}, references, reference_order, character_labels


def _read_transcripts(folder_value):
    folder_value = folder_value.strip() or "reference_transcripts/"
    folder = Path(folder_value).expanduser()
    if not folder.is_absolute():
        folder = ROOT / folder
    if not folder.is_dir():
        return [], f"Reference transcripts folder not found: {folder_value}. Prompts will be built without examples."

    try:
        paths = sorted((path for path in folder.iterdir() if path.is_file() and path.suffix.lower() == ".txt"),
                       key=lambda path: (path.name.casefold(), path.name))
    except OSError:
        return [], f"Reference transcripts folder cannot be read: {folder_value}. Prompts will be built without examples."
    transcripts = []
    unreadable = []
    for path in paths:
        if len(transcripts) >= 3:
            break
        try:
            content = path.read_text(encoding="utf-8").strip()
        except OSError:
            unreadable.append(path.name)
            continue
        if content:
            transcripts.append({"filename": path.name, "text": content})
    if transcripts:
        notice = f"Using {len(transcripts)} reference transcript(s) from {folder_value}."
        if unreadable:
            notice += f" Could not read: {', '.join(unreadable)}."
        return transcripts, notice
    if unreadable:
        return [], f"No readable .txt reference transcripts found in {folder_value}. Prompts will be built without examples."
    return [], f"No .txt reference transcripts found in {folder_value}. Prompts will be built without examples."


def _artifact(source, short_number, transcripts):
    plan_template = PLAN_PROMPT.read_text(encoding="utf-8").strip()
    script_template = SCRIPT_PROMPT.read_text(encoding="utf-8").strip()
    polish_template = POLISH_PROMPT.read_text(encoding="utf-8").strip()
    plan_source = {
        "series": source["series"],
        "chapters": [
            {key: value for key, value in chapter.items() if key != "source_beats"} | {
                "source_beats": [{"narration": beat["narration"]} for beat in chapter["source_beats"]]
            }
            for chapter in source["chapters"]
        ],
    }
    plan = (
        f"# Short {short_number} — PLAN\n\n{plan_template}\n\n"
        "## Reference transcripts (style examples only; do not reuse their stories)\n\n"
        f"````json\n{json.dumps(transcripts, ensure_ascii=False, indent=2)}\n````\n\n"
        "## Source chapters (story evidence; no panel references)\n\n"
        f"````json\n{json.dumps(plan_source, ensure_ascii=False, indent=2)}\n````\n"
    )
    script = f"# Short {short_number} — SCRIPT\n\n{script_template}\n"
    polish = (
        f"# Short {short_number} — POLISH + FORMAT\n\n{polish_template}\n\n"
        "## Script from Stage 2 — paste it here\n\n"
        "[PASTE THE TITLE AND PLAIN NARRATION FROM STAGE 2 HERE]\n\n"
        "## This Short's source chapters and panel references\n\n"
        "Use these text references only; no images are provided.\n\n"
        f"````json\n{json.dumps(source, ensure_ascii=False, indent=2)}\n````\n"
    )
    return {"plan": plan, "script": script, "polish": polish,
            "chapters": [chapter["chapter"] for chapter in source["chapters"]]}


def _chapter_groups(chapters, chapters_per_short, short_count):
    groups = [chapters[index:index + chapters_per_short]
              for index in range(0, len(chapters), chapters_per_short)]
    if len(groups) < short_count:
        raise ValueError(
            f"This range makes {len(groups)} chapter group(s) at {chapters_per_short} chapter(s) per Short, "
            f"but {short_count} Short(s) were requested. Choose a wider range or fewer chapters per Short."
        )
    return groups[:short_count]


def _strict_json(text):
    def unique(pairs):
        value = dict(pairs)
        if len(value) != len(pairs):
            raise ValueError("The response has duplicate JSON keys.")
        return value

    return json.loads(text, object_pairs_hook=unique, parse_constant=lambda value: (_ for _ in ()).throw(
        ValueError(f"Invalid JSON value: {value}.")))


def _word_count(text):
    return len(text.split())


def _sentence_count(text):
    return len(re.findall(r"[.!?]+(?:[\"'”’)]*)?(?=\s|$)", text.strip()))


def _first_sentence(text):
    match = re.search(r"[.!?]+(?:[\"'”’)]*)?(?=\s|$)", text.strip())
    return text.strip()[:match.end()] if match else text.strip()


def _find_character_name(text, character_labels):
    for name, audience_label in character_labels.items():
        words = re.findall(r"[a-z0-9]+", name.casefold())
        if words and all(word in GENERIC_ROLE_WORDS for word in words):
            continue
        if re.search(r"(?<!\w)" + re.escape(name) + r"(?!\w)", text, flags=re.IGNORECASE):
            return name, audience_label
    return None


def _validate_response(response, source, reference_order, character_labels, requested_count):
    if len(response) > MAX_RESPONSE_CHARS:
        raise ValueError("The Gemini response is too long to validate.")
    try:
        result = _strict_json(response)
    except (json.JSONDecodeError, ValueError) as exc:
        raise ValueError(f"Paste the JSON object Gemini returned. {exc}") from exc
    if not isinstance(result, dict) or result.get("series") != source["series"]:
        raise ValueError("The response must name the selected series exactly.")
    shorts = result.get("shorts")
    if not isinstance(shorts, list) or len(shorts) != requested_count:
        raise ValueError(f"The response must contain exactly {requested_count} Short(s).")

    used_references = set()
    reports = []
    for short_index, short in enumerate(shorts, 1):
        if not isinstance(short, dict):
            raise ValueError(f"Short {short_index} must be an object.")
        title = short.get("title", "")
        if not isinstance(title, str) or not 5 <= _word_count(title) <= 9:
            raise ValueError(f"Short {short_index}: title must be 5–9 words.")
        title_name = _find_character_name(title, character_labels)
        if title_name:
            name, label = title_name
            raise ValueError(f"Short {short_index}: remove character name “{name}” from the title; use the character’s clear role or relationship instead.")
        beats = short.get("beats")
        if not isinstance(beats, list) or not beats:
            raise ValueError(f"Short {short_index} needs narration beats.")

        narration_parts = []
        shots = []
        previous_order = -1
        previous_timestamp = -1
        for beat_index, beat in enumerate(beats, 1):
            if not isinstance(beat, dict):
                raise ValueError(f"Short {short_index}, beat {beat_index} must be an object.")
            timestamp = beat.get("timestamp", "")
            time_match = re.fullmatch(r"\[(\d{1,2}):(\d{2})\]", timestamp) if isinstance(timestamp, str) else None
            if not time_match:
                raise ValueError(f"Short {short_index}, beat {beat_index}: timestamp must look like [0:00].")
            seconds = int(time_match.group(1)) * 60 + int(time_match.group(2))
            if beat_index == 1 and seconds != 0 or seconds <= previous_timestamp:
                raise ValueError(f"Short {short_index}: timestamps must start at [0:00] and increase.")
            previous_timestamp = seconds

            narration_text = beat.get("narration", "")
            if not isinstance(narration_text, str) or not narration_text.strip():
                raise ValueError(f"Short {short_index}, beat {beat_index} needs narration text.")
            narration_parts.append(narration_text.strip())
            beat_shots = beat.get("shots")
            if not isinstance(beat_shots, list) or not beat_shots:
                raise ValueError(f"Short {short_index}, beat {beat_index} needs at least one panel cue.")

            cue_end = 0
            for shot in beat_shots:
                if not isinstance(shot, dict):
                    raise ValueError(f"Short {short_index}: each shot must include a panel reference and cue.")
                chapter, panel_id, cue = shot.get("chapter"), shot.get("panel_id"), shot.get("cue")
                if not isinstance(chapter, str) or not isinstance(panel_id, str):
                    raise ValueError(f"Short {short_index}: chapter and panel_id must be text values.")
                ref = (chapter, panel_id)
                if ref not in reference_order:
                    raise ValueError(f"Short {short_index}: unknown panel reference {chapter} / {panel_id}.")
                if ref in used_references:
                    raise ValueError(
                        f"Short {short_index}: panel {chapter} / {panel_id} is reused. Each panel can appear only once."
                    )
                order = reference_order[ref]
                if order <= previous_order:
                    raise ValueError(f"Short {short_index}: panel references must follow source reading order.")
                if not isinstance(cue, str) or not cue.strip():
                    raise ValueError(f"Short {short_index}: every panel needs a cue phrase.")
                cue_at = narration_text.find(cue)
                if cue_at < cue_end or cue_at < 0 or narration_text.find(cue, cue_at + 1) >= 0:
                    raise ValueError(f"Short {short_index}: each cue must appear once in its beat, in order.")
                cue_end = cue_at + len(cue)
                used_references.add(ref)
                previous_order = order
                shots.append(shot)

        if not 5 <= len(shots) <= 120:
            raise ValueError(f"Short {short_index} needs 5–120 panel cues; found {len(shots)}.")
        spoken = " ".join(narration_parts)
        spoken_name = _find_character_name(spoken, character_labels)
        if spoken_name:
            name, label = spoken_name
            raise ValueError(f"Short {short_index}: narration uses character name “{name}”. Replace it with the character’s clear role or relationship instead.")
        words = _word_count(spoken)
        sentences = _sentence_count(spoken)
        if not 230 <= words <= 1200:
            raise ValueError(f"Short {short_index} has {words} spoken words; target 230–240.")
        if sentences not in range(10, 13):
            raise ValueError(f"Short {short_index} has {sentences} sentences; target 10–12.")
        hook_words = _word_count(_first_sentence(spoken))
        if not 10 <= hook_words <= 30:
            raise ValueError(f"Short {short_index}'s first sentence needs a 10–30 word hook; found {hook_words}.")

        stats = short.get("stats")
        if not isinstance(stats, dict):
            stats = {}
            short["stats"] = stats
        estimate = words / 3.25
        minimum_shots = math.ceil(estimate / 1.2 / 1.5)
        if len(shots) < minimum_shots:
            raise ValueError(
                f"Short {short_index} needs at least {minimum_shots} matched panel cues "
                f"for the estimated runtime; Gemini supplied {len(shots)}."
            )
        # These are mechanical facts about the narration; Gemini's copied stats
        # are often off by a little, so always replace them with Bliss's counts.
        stats["spoken_words"] = words
        stats["sentences"] = sentences
        stats["estimated_seconds"] = round(estimate, 1)
        ending_type = stats.get("ending_type")
        if not isinstance(ending_type, str) or ending_type not in {"open_loop", "quip", "punchline"}:
            raise ValueError(f"Short {short_index}: ending_type must be open_loop, quip, or punchline.")
        reports.append({"title": title, "spoken_words": words, "estimated_seconds": round(estimate, 1),
                        "sentences": sentences, "shots": len(shots)})

    return {"valid": True, "shorts": reports,
            "normalized_response": json.dumps(result, ensure_ascii=False, indent=2),
            "note": "Bliss recalculated word, sentence and duration stats. Check story accuracy against the saved text."}


def install(app, downloads):
    @router.post("/source")
    def source_pack(body: SourceRequest, request: Request):
        studio_bridge.local_request(request)
        try:
            if len(set(body.chapters)) != len(body.chapters):
                raise ValueError("Choose each chapter only once.")
            groups = _chapter_groups(body.chapters, body.chapters_per_short, body.short_count)
            transcripts, transcript_notice = _read_transcripts(body.transcript_folder)
            shorts = []
            for short_number, group in enumerate(groups, 1):
                short_request = body.model_copy(update={"chapters": group, "short_count": 1})
                source, _, _, _ = _source(downloads, short_request)
                shorts.append(_artifact(source, short_number, transcripts))
            schema = json.loads(SCHEMA.read_text(encoding="utf-8"))
            schema["properties"]["shorts"]["minItems"] = 1
            schema["properties"]["shorts"]["maxItems"] = 1
            included_chapters = [chapter for group in groups for chapter in group]
            return {"shorts": shorts, "series": body.series,
                    "chapters": included_chapters, "short_count": body.short_count,
                    "chapters_per_short": body.chapters_per_short,
                    "unused_chapters": body.chapters[len(included_chapters):],
                    "transcript_notice": transcript_notice,
                    "structured_output_schema": schema,
                    "schema_filename": SCHEMA.name}
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc

    @router.post("/validate")
    def validate_pack(body: ValidateRequest, request: Request):
        studio_bridge.local_request(request)
        try:
            source, _, order, character_labels = _source(downloads, body)
            return _validate_response(body.response, source, order, character_labels, body.short_count)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc

    app.include_router(router)
