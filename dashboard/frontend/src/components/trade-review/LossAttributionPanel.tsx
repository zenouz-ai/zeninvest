import { useEffect, useState } from 'react'
import { outcomesApi, type ExitAttributionReport } from '../../api/client'
import { Panel } from '../Panel'
import { SectionHeader } from '../SectionHeader'
import { SkeletonCard } from '../Skeleton'

function gbp(value: number): string {
  const sign = value >= 0 ? '' : '−'
  return `${sign}£${Math.abs(value).toFixed(2)}`
}

export function LossAttributionPanel() {
  const [windowDays, setWindowDays] = useState(30)
  const [report, setReport] = useState<ExitAttributionReport | null>(null)
  const [loading, setLoading] = useState(true)

  useEffect(() => {
    let cancelled = false
    setLoading(true)
    outcomesApi
      .getAttribution(windowDays)
      .then((data) => {
        if (!cancelled) setReport(data)
      })
      .catch(() => {
        if (!cancelled) setReport(null)
      })
      .finally(() => {
        if (!cancelled) setLoading(false)
      })
    return () => {
      cancelled = true
    }
  }, [windowDays])

  if (loading) return <SkeletonCard />

  return (
    <Panel>
      <div className="flex flex-wrap items-start justify-between gap-3 mb-4">
        <SectionHeader
          title="Loss attribution"
          subtitle="Realized closes grouped by sell-order exit trigger and deterministic reason code."
        />
        <div className="flex gap-2 text-xs">
          {[7, 30].map((days) => (
            <button
              key={days}
              type="button"
              className={`rounded px-2 py-1 border ${
                windowDays === days
                  ? 'border-cyan text-cyan bg-cyan/10'
                  : 'border-terminal-border text-terminal-text-muted'
              }`}
              onClick={() => setWindowDays(days)}
            >
              {days}d
            </button>
          ))}
        </div>
      </div>
      {!report || report.total_trades === 0 ? (
        <p className="text-sm text-terminal-text-muted">No closed trades in the selected window.</p>
      ) : (
        <>
          <p className="text-sm text-terminal-text-muted mb-3">
            {report.total_trades} trades · {report.total_losses} losses · net {gbp(report.total_pnl_gbp)}
          </p>
          <div className="overflow-x-auto">
            <table className="w-full text-sm font-mono">
              <thead>
                <tr className="text-left text-xs uppercase text-terminal-text-muted border-b border-terminal-border">
                  <th className="py-2 pr-3">Trigger</th>
                  <th className="py-2 pr-3">Reason</th>
                  <th className="py-2 pr-3">N</th>
                  <th className="py-2 pr-3">Losses</th>
                  <th className="py-2 pr-3">Avg P&L%</th>
                  <th className="py-2 pr-3">Avg hold</th>
                  <th className="py-2">Net GBP</th>
                </tr>
              </thead>
              <tbody>
                {report.rows.map((row) => (
                  <tr key={`${row.exit_trigger_type}-${row.deterministic_exit_reason_code}`} className="border-b border-terminal-border/50">
                    <td className="py-2 pr-3">{row.exit_trigger_type}</td>
                    <td className="py-2 pr-3">{row.deterministic_exit_reason_code}</td>
                    <td className="py-2 pr-3">{row.trade_count}</td>
                    <td className="py-2 pr-3 text-red-400">{row.loss_count}</td>
                    <td className="py-2 pr-3">{row.avg_pnl_pct != null ? `${row.avg_pnl_pct.toFixed(1)}%` : '—'}</td>
                    <td className="py-2 pr-3">{row.avg_holding_days != null ? `${row.avg_holding_days.toFixed(1)}d` : '—'}</td>
                    <td className={`py-2 ${row.total_pnl_gbp >= 0 ? 'text-emerald' : 'text-red-400'}`}>
                      {gbp(row.total_pnl_gbp)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}
    </Panel>
  )
}
