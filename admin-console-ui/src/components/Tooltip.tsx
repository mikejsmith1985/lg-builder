// Tooltip — reusable hover tooltip with no external dependencies.
//
// The tooltip body is rendered into a portal at document.body and positioned with `fixed`
// coordinates computed from the trigger's bounding rect, then clamped to the viewport. This
// means it can never be clipped by a parent's `overflow-hidden`/`overflow-auto` (the bug where
// field tooltips were cut off inside cards) and never runs off the screen edge.
import { useLayoutEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'

interface TooltipProps {
  content: string
  children: React.ReactNode
  position?: 'top' | 'bottom' | 'right'
}

const TOOLTIP_MAX_WIDTH = 320 // px — mirrors the previous max-w-xs
const VIEWPORT_MARGIN = 8 // keep this much gap from every screen edge

export function Tooltip({ content, children, position = 'top' }: TooltipProps) {
  const triggerRef = useRef<HTMLSpanElement>(null)
  const [visible, setVisible] = useState(false)
  const [coords, setCoords] = useState<{ top: number; left: number; transform: string } | null>(null)

  // Recompute placement whenever the tooltip becomes visible (after the trigger has laid out).
  useLayoutEffect(() => {
    if (!visible || !triggerRef.current) return
    const rect = triggerRef.current.getBoundingClientRect()
    const viewportWidth = window.innerWidth
    const viewportHeight = window.innerHeight
    const halfWidth = Math.min(TOOLTIP_MAX_WIDTH, viewportWidth - 2 * VIEWPORT_MARGIN) / 2

    // Flip a 'top' tooltip below the trigger when there isn't room above it (e.g. near the header).
    const resolvedPosition = position === 'top' && rect.top < 96 ? 'bottom' : position

    if (resolvedPosition === 'right') {
      const top = Math.min(Math.max(rect.top + rect.height / 2, VIEWPORT_MARGIN), viewportHeight - VIEWPORT_MARGIN)
      setCoords({ top, left: rect.right + VIEWPORT_MARGIN, transform: 'translateY(-50%)' })
      return
    }

    const centerX = Math.min(
      Math.max(rect.left + rect.width / 2, VIEWPORT_MARGIN + halfWidth),
      viewportWidth - VIEWPORT_MARGIN - halfWidth,
    )
    if (resolvedPosition === 'bottom') {
      setCoords({ top: rect.bottom + VIEWPORT_MARGIN, left: centerX, transform: 'translate(-50%, 0)' })
    } else {
      setCoords({ top: rect.top - VIEWPORT_MARGIN, left: centerX, transform: 'translate(-50%, -100%)' })
    }
  }, [visible, position])

  return (
    <span
      ref={triggerRef}
      className="relative inline-flex items-center"
      onMouseEnter={() => setVisible(true)}
      onMouseLeave={() => setVisible(false)}
    >
      {children}
      {visible &&
        coords &&
        createPortal(
          <span
            role="tooltip"
            style={{
              position: 'fixed',
              top: coords.top,
              left: coords.left,
              transform: coords.transform,
              maxWidth: TOOLTIP_MAX_WIDTH,
            }}
            className="z-[100] w-max px-3 py-1.5 rounded-lg bg-gray-800 border border-gray-700
              text-xs text-gray-200 shadow-xl shadow-black/40 whitespace-normal leading-relaxed
              pointer-events-none"
          >
            {content}
          </span>,
          document.body,
        )}
    </span>
  )
}

/** InfoTip — small info icon that shows a tooltip on hover */
export function InfoTip({ tip }: { tip: string }) {
  return (
    <Tooltip content={tip}>
      <span className="ml-1.5 text-gray-500 hover:text-cyan-400 cursor-help text-xs select-none">
        &#9432;
      </span>
    </Tooltip>
  )
}
