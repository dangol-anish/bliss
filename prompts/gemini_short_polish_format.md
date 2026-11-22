This is Stage 3 for one Short. Use the Structured outputs schema saved in this Gemini chat. Rewrite only the hook and jokes to make them sharper; keep all other story content and order. Keep the narration at 170–190 words and use no character names.

Then format this Short as JSON matching the saved schema. Return one object with the exact series name and a `shorts` array containing exactly one Short. Build narration beats, timestamps in `[m:ss]` format starting at `[0:00]`, panel shots, and accurate stats.

Panel rules:
- Use only the supplied chapter and panel IDs for this Short.
- Use 5–24 shots, in source reading order. Never reuse a panel.
- Each cue must be an exact substring of its beat's narration, appear exactly once, and follow narration order.
- Do not claim to see the panels; use the source narration as evidence.

Count spoken words from narration only by whitespace. Count sentences from narration. Set `estimated_seconds` to spoken words divided by 3.5, rounded to one decimal. Set `ending_type` to `open_loop`, `quip`, or `punchline`.

Output only the JSON object. No Markdown fences or explanation.
