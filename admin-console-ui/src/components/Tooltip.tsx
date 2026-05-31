// Tooltip — reusable hover tooltip with no external dependencies.
import { useState } from 'react'

interface TooltipProps {
  content: string
  children: React.ReactNode
  position?: 'top' | 'bottom' | 'right'
}

export function Tooltip({ content, children, position = 'top' }: TooltipProps) {
  const [visible, setVisible] = useState(false)

  const posClasses =
    position === 'top'
      ? 'bottom-full left-1/2 -translate-x-1/2 mb-2'
      : position === 'bottom'
      ? 'top-full left-1/2 -translate-x-1/2 mt-2'
      : 'left-full top-1/2 -translate-y-1/2 ml-2'

  return (
    <span
      className="relative inline-flex items-center"
      onMouseEnter={() => setVisible(true)}
      onMouseLeave={() => setVisible(false)}
    >
      {children}
      {visible && (
        <span
          className={`absolute z-50 w-max max-w-xs px-3 py-1.5 rounded-lg
            bg-gray-800 border border-gray-700 text-xs text-gray-200
            shadow-xl shadow-black/40 whitespace-normal leading-relaxed
            animate-in ${posClasses}`}
        >
          {content}
        </span>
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
