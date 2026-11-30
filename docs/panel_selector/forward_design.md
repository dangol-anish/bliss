# Panel review design

## Preserve the detection proposal

Add an optional `proposal` object to `.bliss-panels.json`. Keep `source` and `boxes` as the strip fingerprint and latest saved geometry. The existing reader can continue reading those fields. Proposed fields are `proposal.boxes`, `proposal.pipeline_version`, and `proposal.created_at`. The proposal geometry uses the same strip coordinates and source fingerprint as the saved boxes.

Write the proposal at detection time and carry it forward unchanged when saving reviewed boxes for the same source. Add an explicit review timestamp only when Save Edits succeeds. Older files without a proposal can still be opened and edited. For those files, leave the proposal absent until a fresh detection or explicit proposal capture provides one. Changes to the strip source invalidate both geometries under the existing source check. A proposal and a saved revision establish a pair, while recording each edit would need a separate design.

## Cycle alternative extents

A future Panels action could read shadow `proposed.json` for the selected chapter after checking the strip fingerprint and coordinate bounds. Use the selected proposal's score, source tags, and three ranked alternative boxes. Show the active alternative in the existing selection outline. A keyboard shortcut cycles through base and alternative extents, and Undo restores the prior extent. Save Edits commits the chosen bounds through the normal review path. The JSON remains an experiment artifact until a separately authorized app change exposes it.
