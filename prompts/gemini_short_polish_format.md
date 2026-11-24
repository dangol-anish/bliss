This is Stage 3 for one Short. Use the Structured outputs schema saved in this Gemini chat. Rewrite only the hook and jokes to make them sharper; keep all other story content and order. Keep the narration at 230–240 words and exactly 10–12 sentences, with no character names. Target about 60 seconds after 1.2× playback based on the Enzo voice's observed pace; actual generated duration can vary.

Before formatting, count the sentences using Bliss's rule: a period, question mark, or exclamation mark followed by whitespace or the end of the narration ends a sentence. If Stage 2 has more than 12 or fewer than 10 sentences, make the smallest wording edits needed to combine or split sentences while preserving every story event and its order. Recount until there are exactly 10–12 sentences. This is the only allowed narration change beyond sharpening the hook and jokes.

Keep the title and final narration advertiser-conscious: remove profanity, slurs, explicit sexual wording, and graphic violence terms or details. For fictional death or beheading, use a clear, non-graphic phrase such as “gets unalived,” “gets taken out,” or “doesn’t make it.” Never describe gore, blood, or body parts.

Then format this Short as JSON matching the saved schema. Return one object with the exact series name and a `shorts` array containing exactly one Short. Build narration beats, timestamps in `[m:ss]` format starting at `[0:00]`, panel shots, and accurate stats.

Panel rules:
- Use only the supplied chapter and panel IDs for this Short.
- Aim for 55–65 distinct shots for a roughly 60–65 second Short. Choose each panel by matching its source cue and source narration to the specific action, reaction, or detail being spoken. Never select a panel simply because it is nearby.
- Put the first cue at the first spoken word. Space cues roughly every 3–4 spoken words and cover the final words too. Aim for panel holds under 1.5 seconds at 1.2× playback; actual speech timing can vary, so preserve narration order and do not invent cues. If exact word timestamps are supplied, use those instead of estimating.
- Keep selections in source reading order and never reuse a panel.
- Each cue must be an exact substring of its beat's narration, appear exactly once, and follow narration order.
- Do not claim to see the panels; use the source narration as evidence.

Set `ending_type` to `open_loop`, `quip`, or `punchline`. Bliss recalculates spoken word count, sentence count, and estimated duration from the final narration after you reply.

Before returning JSON, verify that the narration has 230–240 whitespace-separated words and 10–12 sentences by the rule above. Fix either count before formatting the final response.

Output only the JSON object. No Markdown fences or explanation.
