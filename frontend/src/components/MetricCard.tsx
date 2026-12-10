import type { ReactNode } from 'react'

interface MetricCardProps {
  label: string
  value: string
  caption?: string
  icon: ReactNode
  tone: 'violet' | 'blue' | 'green' | 'red' | 'amber'
}

const toneStyles = {
  violet: { background: '#efefff', color: '#6367d8' },
  blue: { background: '#eaf4ff', color: '#4287c9' },
  green: { background: '#eaf8f1', color: '#299669' },
  red: { background: '#fff0f1', color: '#cf5963' },
  amber: { background: '#fff7e6', color: '#c18a21' },
}

export function MetricCard({
  label,
  value,
  caption,
  icon,
  tone,
}: MetricCardProps) {
  return (
    <article className="card metric-card">
      <div className="metric-top">
        <span>{label}</span>
        <span className="metric-icon" style={toneStyles[tone]}>
          {icon}
        </span>
      </div>
      <div className="metric-value">{value}</div>
      {caption && <div className="metric-caption">{caption}</div>}
    </article>
  )
}
