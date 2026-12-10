import { Cpu, RefreshCw, Server } from 'lucide-react'
import { useCallback } from 'react'
import { EmptyState, ErrorBanner, LoadingState, RefreshButton } from '../components/Feedback'
import { PageHeading } from '../components/PageHeading'
import { StatusBadge } from '../components/StatusBadge'
import { usePolling } from '../hooks/usePolling'
import { listNodes } from '../services/api'
import type { GpuNode } from '../services/types'

function formatDate(value: string | null): string {
  if (!value) return 'Not scheduled'
  const date = new Date(value)
  return Number.isNaN(date.getTime())
    ? 'Not available'
    : new Intl.DateTimeFormat(undefined, {
        year: 'numeric',
        month: 'short',
        day: 'numeric',
        hour: '2-digit',
        minute: '2-digit',
        timeZone: 'UTC',
      }).format(date) + ' UTC'
}

function NodeCard({ node }: { node: GpuNode }) {
  const free = Math.max(
    0,
    node.total_gpus - node.allocated_gpus - node.reserved_gpus,
  )
  const utilization =
    node.total_gpus > 0
      ? Math.min(100, (node.allocated_gpus / node.total_gpus) * 100)
      : 0

  return (
    <article className="card node-card">
      <div className="node-card-top">
        <div>
          <div className="node-name">{node.node_type}</div>
          <div className="node-id mono" title={node.id}>ID {node.id.slice(0, 13)}</div>
        </div>
        <StatusBadge status={node.status} />
      </div>

      <div className="node-metrics">
        <div className="node-metric">
          <span>Total GPUs</span>
          <strong>{node.total_gpus}</strong>
        </div>
        <div className="node-metric">
          <span>Allocated</span>
          <strong>{node.allocated_gpus}</strong>
        </div>
        <div className="node-metric">
          <span>Free</span>
          <strong>{free}</strong>
        </div>
      </div>

      <div className="detail-row" style={{ marginBottom: 8 }}>
        <span>GPU utilization</span>
        <strong>{utilization.toFixed(0)}%</strong>
      </div>
      <div
        aria-label={`${utilization.toFixed(0)} percent of GPUs allocated`}
        className="progress-track"
      >
        <div className="progress-fill" style={{ width: `${utilization}%` }} />
      </div>

      <div className="node-detail-list" style={{ marginTop: 14 }}>
        <div className="detail-row">
          <span>Reserved GPUs</span>
          <strong>{node.reserved_gpus}</strong>
        </div>
        <div className="detail-row">
          <span>Assigned team</span>
          <strong>{node.assigned_team ?? 'Unassigned'}</strong>
        </div>
        <div className="detail-row">
          <span>Launched</span>
          <strong>{formatDate(node.launched_at)}</strong>
        </div>
        {node.status === 'launching' && (
          <div className="detail-row">
            <span>Expected ready time</span>
            <strong>{formatDate(node.ready_at)}</strong>
          </div>
        )}
        {node.status === 'ready' && (
          <div className="detail-row">
            <span>Ready since</span>
            <strong>{formatDate(node.ready_at)}</strong>
          </div>
        )}
        <div className="detail-row">
          <span>Hourly price</span>
          <strong>${node.hourly_price.toFixed(2)} / hr</strong>
        </div>
      </div>
    </article>
  )
}

export function NodesPage() {
  const fetchNodes = useCallback((signal: AbortSignal) => listNodes(signal), [])
  const { data: nodes, loading, error, refresh } = usePolling(fetchNodes)
  const nodeList = nodes ?? []
  const readyCount = nodeList.filter((node) => node.status === 'ready').length
  const launchingCount = nodeList.filter((node) => node.status === 'launching').length
  const activeCount = nodeList.filter((node) =>
    ['ready', 'launching'].includes(node.status),
  ).length

  return (
    <>
      <PageHeading
        eyebrow="Compute capacity"
        title="GPU nodes"
        description="Inspect node readiness, team isolation and GPU allocation."
        actions={<RefreshButton onClick={refresh} label="Refresh" />}
      />

      <div className="metric-grid" style={{ gridTemplateColumns: 'repeat(3, minmax(0, 1fr))' }}>
        <article className="card metric-card">
          <div className="metric-top">
            <span>Active nodes</span>
            <span className="metric-icon" style={{ background: '#eaf4ff', color: '#4287c9' }}>
              <Server size={16} />
            </span>
          </div>
          <div className="metric-value">{activeCount}</div>
          <div className="metric-caption">Launching and ready</div>
        </article>
        <article className="card metric-card">
          <div className="metric-top">
            <span>Ready</span>
            <span className="metric-icon" style={{ background: '#eaf8f1', color: '#299669' }}>
              <Cpu size={16} />
            </span>
          </div>
          <div className="metric-value">{readyCount}</div>
          <div className="metric-caption">Available for assigned team workloads</div>
        </article>
        <article className="card metric-card">
          <div className="metric-top">
            <span>Launching</span>
            <span className="metric-icon" style={{ background: '#fff7e6', color: '#c18a21' }}>
              <RefreshCw size={16} />
            </span>
          </div>
          <div className="metric-value">{launchingCount}</div>
          <div className="metric-caption">Become ready as simulated time advances</div>
        </article>
      </div>

      {error && (
        <div style={{ marginBottom: 15 }}>
          <ErrorBanner message={error} onRetry={refresh} />
        </div>
      )}
      {loading && !nodes ? (
        <LoadingState label="Loading nodes…" />
      ) : nodeList.length === 0 ? (
        <section className="card">
          <EmptyState
            title="No nodes launched"
            message="Submit a job that needs GPU capacity to trigger a fake node launch."
          />
        </section>
      ) : (
        <section className="node-grid" aria-label="GPU nodes">
          {nodeList.map((node) => <NodeCard key={node.id} node={node} />)}
        </section>
      )}
      <p className="subtle" style={{ marginTop: 13 }}>
        Node state refreshes every 5 seconds. The simulator controls readiness
        and termination; no real cloud machines are used.
      </p>
    </>
  )
}
