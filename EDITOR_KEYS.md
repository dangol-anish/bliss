# Panels Fast edit keys

- W: next box. 2: previous box. Z deletes the selected box. Delete or Backspace also deletes.
- X: next boundary-touching or overlapping box (temporary suspicious-box fallback; classifier scores are not connected).
- G: next uncovered vertical interval between detected flat gutter bands.
- 1 / 2 / 3 / 4 selects left / top / right / bottom edge. 0 selects the whole box.
- Arrow keys jump the selected edge to a nearby box edge or gutter line. If no line is available, they nudge 1 px. Alt+arrow nudges 10 px; Cmd+arrow nudges 1 px. Shift+arrow selects the opposite edge.
- A adds a starter box at the viewport center. Click empty space for the top-left corner, then click again for the bottom-right corner. Corners clicked in black areas snap to the nearest dark-to-art edge. N also starts this two-click draw. Double-click the same empty point to add its gutter-bounded region.
- Click an edge, move, click again to reframe; Cmd disables snapping. Esc cancels a pending click-grab.
- Shift+click selects multiple boxes. Z, Delete, or Backspace removes the selection.
- Cmd/Ctrl+Z undoes. Cmd/Ctrl+Shift+Z redoes. Cmd/Ctrl+S saves.
- ? opens help. Escape clears selection.
