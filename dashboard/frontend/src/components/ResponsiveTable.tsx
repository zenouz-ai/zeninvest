import type { ReactNode } from 'react'

interface ResponsiveTableProps {
  children: ReactNode
  label: string
}

/**
 * Keeps wide data tables readable on narrow viewports.
 *
 * The explicit minimum width makes this region scroll horizontally instead of
 * letting the global overflow-wrap rules collapse columns to one character.
 */
export function ResponsiveTable({ children, label }: ResponsiveTableProps) {
  return (
    <div
      aria-label={label}
      className="overflow-x-auto focus-ring"
      role="region"
      tabIndex={0}
    >
      <table className="w-full min-w-[56rem] max-w-none whitespace-nowrap text-sm">
        {children}
      </table>
    </div>
  )
}
