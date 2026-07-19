import { useEffect, useState } from 'react'
import { outcomesApi, type BaselineReviewReport } from '../../api/client'
import { Panel } from '../Panel'
import { SectionHeader } from '../SectionHeader'
import { SkeletonCard } from '../Skeleton'

function passBadge(pass: boolean) {
  return (
    <span className={pass ? 'text-gain font-medium' : 'text-loss font-medium'}>
      {pass ? 'PASS' : 'FAIL'}
    </span>
  )
}

export function BaselineReviewPanel() {
  const [report, setReport] = useState<BaselineReviewReport | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [loading, setLoading] = useState(true)

  useEffect(() => {
    let cancelled = false
    outcomesApi
      .getBaselineReview(30)
      .then((data) => {
        if (!cancelled) setReport(data)
      })
      .catch((err) => {
        if (!cancelled) setError(err instanceof Error ? err.message : 'Failed to load baseline review')
      })
      .finally(() => {
        if (!cancelled) setLoading(false)
      })
    return () => {
      cancelled = true
    }
  }, [])

  if (loading) return <SkeletonCard lines={6} />
  if (error) {
    return (
      <Panel>
        <SectionHeader title="4-week review progress" subtitle="Live metrics vs Jul-11 baseline (§6 checklist)" />
        <p className="text-sm text-loss">{error}</p>
      </Panel>
    )
  }
  if (!report) return null

  const baselineDate = String(report.baseline.baseline_date ?? '2026-07-11')
  const followUp = String(report.baseline.follow_up_date ?? '2026-08-08')
  const closedTrades = Number(report.current.closed_trades ?? 0)
  const windowDays = Number(report.current.window_days ?? 30)

  return (
    <Panel data-testid="baseline-review-panel">
      <SectionHeader
        title="4-week review progress"
        subtitle={`Frozen baseline ${baselineDate} · formal review ${followUp}`}
      />
      <p className="text-sm text-terminal-text-muted mb-3">
        Checklist: {report.checklist_pass_count}/{report.checklist_total} passing ·{' '}
        {closedTrades} closed trades ({windowDays}d)
      </p>
      <div className="overflow-x-auto border border-terminal-border rounded-panel">
        <table className="min-w-full text-xs">
          <thead>
            <tr className="bg-terminal-surface text-terminal-text-muted text-left">
              <th className="px-2 py-1">Metric</th>
              <th className="px-2 py-1">Baseline</th>
              <th className="px-2 py-1">Current</th>
              <th className="px-2 py-1">Target</th>
              <th className="px-2 py-1">Status</th>
            </tr>
          </thead>
          <tbody>
            {report.checklist.map((row) => (
              <tr key={row.metric} className="border-t border-terminal-border/60">
                <td className="px-2 py-1 font-mono">{row.metric}</td>
                <td className="px-2 py-1">{row.baseline != null ? String(row.baseline) : '—'}</td>
                <td className="px-2 py-1">{row.current != null ? String(row.current) : '—'}</td>
                <td className="px-2 py-1">{String(row.target)}</td>
                <td className="px-2 py-1">{passBadge(row.pass)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </Panel>
  )
}
