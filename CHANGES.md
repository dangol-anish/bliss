# Panels keyboard editing

## Existing interactions

In the Panels view (`frontend/panels.jsx`), choose a series and chapter, then detect panels if the chapter has no review. Drag outside a box to draw, Shift-drag to draw over an existing box, drag the box to move it, and drag a handle to resize. Dragging near the viewport's vertical edges scrolls the artwork. The zoom buttons change the artwork scale.

Tab to a box to select it or tab to one of its handles to resize with the arrow keys. Arrows move the selected box or focused handle by one image pixel, or ten with Shift. Delete or Backspace removes the selection. Escape clears it, and Ctrl/Cmd+Z undoes an edit. The toolbar offers Delete, Undo, Save Edits for the current chapter, and Save All for open drafts across chapters.

## Opt-in controls

Turn on **Keyboard editing**, then tab to **Chapter artwork**. The preference is stored locally and starts off. Open **Shortcuts** from the toolbar or press **?** in the artwork viewport.

- **N / P** cycles forward or backward in top-to-bottom, left-to-right reading order.
- **1 / 2 / 3 / 4** chooses the left, top, right, or bottom edge. **0** selects whole-box movement. Arrows nudge by 1 image pixel, or 10 with Shift.
- **A** adds a box centered in the visible viewport, clamped to the strip.
- **Delete / Backspace** removes the selected box. **Escape** clears the selection.
- **Ctrl/Cmd+Z** undoes an edit. **Ctrl/Cmd+Shift+Z** or **Ctrl+Y** redoes it. A new edit clears redo history.
- **Ctrl/Cmd+S** saves the current chapter. **Save All** is reachable by Tab.
- **U** jumps to the next box touching an outer strip boundary and wraps in reading order.

## Uncertainty signal

The detector clips candidates to its processing windows and strip bounds. The saved review contains only a source ID and box coordinates, so the editor can identify contact with the outer strip boundary from current geometry. Boundary contact is a review cue, and manually drawn or edited boxes can meet the same condition. Internal window bounds and detector scores are unavailable in the review.

A future backward-compatible option is an optional sidecar keyed by the strip source and exact box coordinates, carrying raw detector scores and any filter flags. Older chapters and clients could keep using the existing review file. An edited or unmatched box would have no associated score, and older chapters would need a fresh detection run to obtain scores.
