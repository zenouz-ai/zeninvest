import { useEffect, useState } from 'react'
import { outcomesApi, type GuardrailTelemetry } from '../../api/client'
import { Panel } from '../Panel'
import { SectionHeader } from '../SectionHeader'
import { SkeletonCard } from '../Skeleton'

function pctRate(value: number | null | undefined): string {
  if (value == null || Number.isNaN(value)) return '—'
  return `${(value * 100).toFixed(0)}%`
}

export function GuardrailTelemetryPanel() {
  const [windowDays, setWindowDays] = useState(30)
  const [telemetry, setTelemetry] = useState<GuardrailTelemetry | null>(null)
  const [loading, setLoading] = useState(true)

  useEffect(() => {
    let cancelled = false
    setLoading(true)
    outcomesApi
      .getGuardrails(windowDays)
      .then((data) => {
        if (!cancelled) setTelemetry(data)
      })
      .catch(() => {
        if (!cancelled) setTelemetry(null)
      })
      .finally(() => {
        if (!cancelled) setLoading(false)
      })
    return () => {
      cancelled = true
    }
  }, [windowDays])

  if (loading) return <SkeletonCard />

  const blockedCodes = telemetry
    ? Object.entries(telemetry.blocked_by_code).sort((a, b) => b[1] - a[1])
    : []

  return (
    <Panel>
      <div className="flex flex-wrap items-start justify-between gap-3 mb-4">
        <SectionHeader
          title="Exit guardrail health"
          subtitle="hard_exit propose / block / execute rates and BUY guardrail deferrals from cycle summaries."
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
      {!telemetry ? (
        <p className="text-sm text-terminal-text-muted">Guardrail telemetry unavailable.</p>
      ) : (
        <div className="space-y-4 text-sm">
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
            <div>
              <p className="text-xs uppercase text-terminal-text-muted">hard_exit proposed</p>
              <p className="text-lg font-mono">{telemetry.hard_exit_proposed}</p>
            </div>
            <div>
              <p className="text-xs uppercase text-terminal-text-muted">hard_exit blocked</p>
              <p className="text-lg font-mono text-amber">{telemetry.hard_exit_blocked}</p>
            </div>
            <div>
              <p className="text-xs uppercase text-terminal-text-muted">hard_exit executed</p>
              <p className="text-lg font-mono text-emerald">{telemetry.hard_exit_executed}</p>
            </div>
            <div>
              <p className="text-xs uppercase text-terminal-text-muted">approval rate</p>
              <p className="text-lg font-mono">{pctRate(telemetry.hard_exit_approval_rate)}</p>
            </div>
          </div>

          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
            <div>
              <p className="text-xs uppercase text-terminal-text-muted">KPI throttle cycles</p>
              <p className="font-mono">{telemetry.kpi_throttle_cycles}</p>
            </div>
            <div>
              <p className="text-xs uppercase text-terminal-text-muted">BUY blocked (KPI)</p>
              <p className="font-mono">{telemetry.buy_blocked_by_kpi}</p>
            </div>
            <div>
              <p className="text-xs uppercase text-terminal-text-muted">BUY blocked (post-loss)</p>
              <p className="font-mono">{telemetry.buy_blocked_by_post_loss}</p>
            </div>
            <div>
              <p className="text-xs uppercase text-terminal-text-muted">BUY blocked (sub-strategy)</p>
              <p className="font-mono">{telemetry.buy_blocked_by_substrategy}</p>
            </div>
          </div>

          {blockedCodes.length > 0 ? (
            <div>
              <p className="text-xs uppercase text-terminal-text-muted mb-2">Blocked by code</p>
              <ul className="space-y-1 font-mono text-xs">
                {blockedCodes.map(([code, count]) => (
                  <li key={code} className="flex justify-between gap-4 border-b border-terminal-border/40 py-1">
                    <span>{code}</span>
                    <span>{count}</span>
                  </li>
                ))}
              </ul>
            </div>
          ) : null}
        </div>
      )}
    </Panel>
  )
}
