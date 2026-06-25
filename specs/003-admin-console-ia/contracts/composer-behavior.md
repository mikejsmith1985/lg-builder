# Contract: Assistant Composer Sizing (FR-015)

The always-present assistant composer (`admin-console-ui/src/components/chat/ChatPanel.tsx`, the `<textarea>` at ~line 236) must comfortably show its placeholder and grow with input.

## Current state (defect)

```tsx
<textarea
  rows={1}
  placeholder="Ask anything, or describe what to build…"
  className="flex-1 resize-none ... px-3 py-2 text-sm ... max-h-32"
/>
```

`rows={1}` shows a single text line; the placeholder wraps to two lines and the second ("…what to build…") is clipped. No auto-grow: typing multiple lines does not enlarge the box.

## Required behavior

| ID | Requirement | How to verify |
|----|-------------|---------------|
| C-1 | The full placeholder is visible when the composer is empty (no clipping) at standard window widths. | Render ChatPanel; assert the placeholder text is fully within the textarea's visible box (min two lines of height). |
| C-2 | Typing multiple lines grows the textarea to fit, up to a max height (~4–5 lines), then scrolls internally. | Simulate input of 6 lines; assert height increased and is clamped at the max; assert `overflow` becomes scrollable past the cap. |
| C-3 | The Send button and attach affordance stay aligned as the box grows. | Visual/RTL check that layout does not break at min and max heights. |
| C-4 | No new dependency is added; behavior uses the textarea + a height-to-scrollHeight effect. | Inspect imports; only React + existing utilities. |

## Implementation note (non-binding)

A minimal approach: set a min-height equal to two text lines (so C-1 holds), and on `input`/value change set the element height to `min(scrollHeight, maxHeight)` with `overflow-y` auto past the cap. Keep `resize-none`. The exact CSS/JS is for the implementation phase; this contract fixes the observable behavior only.
