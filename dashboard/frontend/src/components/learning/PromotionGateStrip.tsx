import type { LearningEvaluationSummary, NorthStarMetrics } from '../../api/client'
import { Panel } from '../Panel'
import { SectionHeader } from '../SectionHeader'

interface PromotionGateStripProps {
  evaluation: LearningEvaluationSummary | null
  northStar: NorthStarMetrics | null
}

export function PromotionGateStrip({ evaluation, northStar }: PromotionGateStripProps) {
  const gates = (evaluation?.gates ?? {}) as Record<string, unknown>
  const tiers = (gates.tiers as Array<Record<string, unknown>>) ?? []
  const summary = String(gates.summary ?? '')
  const evaluationClosedTrades = evaluation?.closed_trades
  const closedTrades = evaluationClosedTrades ?? northStar?.total_trades ?? 0
  const closedTradesLabel = evaluationClosedTrades == null
    ? `Closed trades (${northStar?.window_days ?? 90}d window)`
    : 'Evaluation closed trades'
  const influenceTier = tiers.find((tier) => String(tier.tier_id) === 'influence_review')
  const liveTier = tiers.find((tier) => String(tier.tier_id) === 'live_influence')
  const influenceReqs = (influenceTier?.requirements ?? {}) as Record<string, unknown>
  const liveReqs = (liveTier?.requirements ?? {}) as Record<string, unknown>
  const influenceGate = Number(influenceReqs.min_closed_trades)
  const liveGate = Number(liveReqs.min_closed_trades)
  const influenceLabel = Number.isFinite(influenceGate) ? String(influenceGate) : 'power-calibrated n'
  const liveLabel = Number.isFinite(liveGate) ? String(liveGate) : 'power-calibrated n'
  const power = (gates.power_analysis ?? {}) as Record<string, unknown>
  const mde200 = power.tier3_n200_big_loser_mde_pp
  const nRequired = power.n_required_big_loser_5pp
  const canDetect = power.tier3_n200_can_detect_5pp === true

  return (
    <Panel data-testid="learning-gates">
      <SectionHeader
        title="Promotion gates"
        subtitle="Safety ladder before any ML/memory influence on live trading."
      />
      <p className="text-xs text-terminal-text-dim mb-3">
        Why: legal/safety ladder — shadow-only until tier 3 ({influenceLabel} closed trades) and tier 4 ({liveLabel} + sign-off).
      </p>
      <p className="text-sm text-terminal-text-muted mb-2">
        {closedTradesLabel}: <span className="font-mono text-terminal-text">{closedTrades}</span>
        {' · '}
        Influence review at <span className="font-mono">{influenceLabel}</span>
        {' · '}
        Live influence at <span className="font-mono">{liveLabel}</span> + sign-off
      </p>
      {summary ? <p className="text-sm text-terminal-text-muted mb-3">{summary}</p> : null}
      {typeof mde200 === 'number' ? (
        <p className="text-xs text-terminal-text-dim mb-3">
          Power (US-11.3): big_loser_rate MDE at n=200 is {mde200}pp
          {canDetect ? ' (can detect 5pp)' : ' (cannot detect a 5pp improvement)'}
          {typeof nRequired === 'number' ? ` · powered floor n=${nRequired}` : ''}.
        </p>
      ) : null}
      {tiers.length > 0 ? (
        <div className="flex flex-wrap gap-2">
          {tiers.map((tier) => (
            <span
              key={String(tier.tier_id)}
              className={`text-xs px-2 py-1 rounded-panel border ${
                tier.passed
                  ? 'border-emerald/40 text-emerald bg-emerald/10'
                  : 'border-terminal-border text-terminal-text-muted'
              }`}
              title={String(tier.description ?? tier.label ?? '')}
            >
              {String(tier.label)}: {tier.passed ? 'PASS' : 'FAIL'}
            </span>
          ))}
        </div>
      ) : (
        <p className="text-sm text-terminal-text-muted">
          No gate evaluation yet. Run weekly export + evaluate, or{' '}
          <code>poetry run python -m src.learning.cli evaluate</code>.
        </p>
      )}
    </Panel>
  )
}
