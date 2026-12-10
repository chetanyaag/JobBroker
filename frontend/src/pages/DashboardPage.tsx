import {
  AlertTriangle,
  ArrowUpRight,
  CircleDollarSign,
  Cpu,
  ListChecks,
  Play,
  Timer,
  Workflow,
} from 'lucide-react'
import { useCallback, useState } from 'react'
import type { FormEvent } from 'react'
import { Link } from 'react-router-dom'
import { ErrorBanner, EmptyState, LoadingState, RefreshButton } from '../components/Feedback'
import { MetricCard } from '../components/MetricCard'
import { PageHeading } from '../components/PageHeading'
import { StatusBadge } from '../components/StatusBadge'
import { usePolling } from '../hooks/usePolling'
import {
  advanceSimulation,
  getCostReport,
  getApiErrorMessage,
  listJobs,
  listNodes,
} from '../services/api'
import type { CostReport, Job, GpuNode } from '../services/types'

function formatCurrency(value: number | undefined): string {
  return new Intl.NumberFormat('en-US', {
    style: 'currency',
    currency: 'USD',
    maximumFractionDigits: 2,
  }).format(value ?? 0)
}

function formatDate(value: string | null): string {
  if (!value) return '—'
  const date = new Date(value)
  return Number.isNaN(date.getTime())
    ? '—'
    : new Intl.DateTimeFormat(undefined, {
        month: 'short',
        day: 'numeric',
        hour: '2-digit',
        minute: '2-digit',
        timeZone: 'UTC',
      }).format(date)
}

function RecentJobs({ jobs }: { jobs: Job[] }) {
  const recent = [...jobs]
    .sort((left, right) => right.submitted_at.localeCompare(left.submitted_at))
    .slice(0, 6)

  return (
    <section className="card">
      <div className="card-header">
        <div>
          <h2 className="card-title">Recent jobs</h2>
          <p className="card-description">Latest submissions across all teams</p>
        </div>
        <Link className="button button-secondary button-small" to="/jobs">
          All jobs <ArrowUpRight size={12} />
        </Link>
      </div>
      {recent.length === 0 ? (
        <EmptyState
          title="No jobs yet"
          message="Submit a job to see it appear here."
        />
      ) : (
        <div className="table-wrap">
          <table className="data-table">
            <thead>
              <tr>
                <th>Job</th>
                <th>Team</th>
                <th>GPUs</th>
                <th>Submitted</th>
                <th>Status</th>
              </tr>
            </thead>
            <tbody>
              {recent.map((job) => (
                <tr key={job.id}>
                  <td className="mono primary-cell">#{job.id.slice(0, 8)}</td>
                  <td className="primary-cell">{job.team}</td>
                  <td>{job.requested_gpus}</td>
                  <td className="muted-cell">{formatDate(job.submitted_at)}</td>
                  <td><StatusBadge status={job.status} /></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  )
}

function GpuUtilization({ nodes }: { nodes: GpuNode[] }) {
  const readyNodes = nodes.filter((node) => node.status === 'ready')
  const total = readyNodes.reduce((sum, node) => sum + node.total_gpus, 0)
  const allocated = readyNodes.reduce((sum, node) => sum + node.allocated_gpus, 0)
  const reserved = readyNodes.reduce((sum, node) => sum + node.reserved_gpus, 0)
  const percentage = total > 0 ? Math.min(100, (allocated / total) * 100) : 0

  return (
    <section className="card">
      <div className="card-header">
        <div>
          <h2 className="card-title">GPU utilization</h2>
          <p className="card-description">Across ready nodes only</p>
        </div>
        <Cpu size={17} color="#6b72d8" />
      </div>
      <div className="card-body">
        <div style={{ display: 'flex', alignItems: 'baseline', gap: 7, marginBottom: 13 }}>
          <strong style={{ color: '#28334a', fontSize: 26, letterSpacing: '-0.04em' }}>
            {percentage.toFixed(0)}%
          </strong>
          <span className="subtle">
            {allocated} allocated / {total} ready GPUs
          </span>
        </div>
        <div className="progress-track" aria-label={`${percentage.toFixed(0)}% GPU utilization`}>
          <div className="progress-fill" style={{ width: `${percentage}%` }} />
        </div>
        <div className="detail-row" style={{ marginTop: 12 }}>
          <span>Reserved GPUs</span>
          <strong>{reserved}</strong>
        </div>
        <div className="detail-row" style={{ marginTop: 8 }}>
          <span>Launching nodes</span>
          <strong>{nodes.filter((node) => node.status === 'launching').length}</strong>
        </div>
      </div>
    </section>
  )
}

function SimulatorControl({
  onAdvanced,
}: {
  onAdvanced: (time: string) => void
}) {
  const [minutes, setMinutes] = useState('8')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [message, setMessage] = useState<string | null>(null)

  const handleAdvance = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    const parsedMinutes = Number(minutes)
    if (!Number.isFinite(parsedMinutes) || parsedMinutes <= 0 || parsedMinutes > 10080) {
      setError('Enter a value greater than 0 and no more than 10,080 minutes.')
      return
    }

    setBusy(true)
    setError(null)
    setMessage(null)
    try {
      const result = await advanceSimulation(parsedMinutes)
      onAdvanced(result.simulated_time)
      setMessage(
        `Advanced to ${formatDate(result.simulated_time)} UTC · ${result.processed_events} events processed`,
      )
    } catch (requestError) {
      setError(getApiErrorMessage(requestError))
    } finally {
      setBusy(false)
    }
  }

  return (
    <section className="card simulator-card">
      <div className="card-header">
        <div>
          <h2 className="card-title">Simulation clock</h2>
          <p className="card-description">Advance time to process node and job events</p>
        </div>
        <Timer size={17} color="#656cda" />
      </div>
      <div className="card-body">
        <p className="subtle" style={{ margin: '0 0 14px' }}>
          The broker does not use real-time sleeps. Advance simulated minutes to
          make launching nodes ready, finish jobs and reap idle nodes.
        </p>
        <form className="simulator-form" onSubmit={handleAdvance}>
          <label className="field">
            Minutes to advance
            <input
              className="input"
              type="number"
              min="0.1"
              max="10080"
              step="any"
              value={minutes}
              onChange={(event) => setMinutes(event.target.value)}
              required
            />
          </label>
          <button className="button" disabled={busy} type="submit">
            {busy ? <span className="spinner" /> : <Play size={13} />}
            {busy ? 'Advancing…' : 'Advance time'}
          </button>
        </form>
        {error && <div style={{ marginTop: 12 }}><ErrorBanner message={error} /></div>}
        {message && (
          <div className="alert alert-success" role="status" style={{ marginTop: 12 }}>
            {message}
          </div>
        )}
      </div>
    </section>
  )
}

export function DashboardPage() {
  const jobsFetcher = useCallback((signal: AbortSignal) => listJobs(signal), [])
  const nodesFetcher = useCallback((signal: AbortSignal) => listNodes(signal), [])
  const costFetcher = useCallback(
    (signal: AbortSignal) => getCostReport({}, signal),
    [],
  )
  const jobsState = usePolling(jobsFetcher)
  const nodesState = usePolling(nodesFetcher)
  const costState = usePolling<CostReport>(costFetcher, 30_000)
  const [lastAdvancedAt, setLastAdvancedAt] = useState<string | null>(null)

  const jobs = jobsState.data ?? []
  const nodes = nodesState.data ?? []
  const refreshing = jobsState.loading || nodesState.loading
  const activeNodes = nodes.filter((node) =>
    ['ready', 'launching'].includes(node.status),
  ).length

  const onAdvanced = (simulatedTime: string) => {
    setLastAdvancedAt(simulatedTime)
    jobsState.refresh()
    nodesState.refresh()
    costState.refresh()
  }

  const errors = [jobsState.error, nodesState.error, costState.error].filter(
    (error): error is string => Boolean(error),
  )

  return (
    <>
      <PageHeading
        eyebrow="Broker overview"
        title="Dashboard"
        description="A live view of job activity, GPU capacity and simulated spend."
        actions={
          <RefreshButton
            onClick={() => {
              jobsState.refresh()
              nodesState.refresh()
              costState.refresh()
            }}
            label={refreshing ? 'Refreshing…' : 'Refresh'}
          />
        }
      />

      {errors.map((error) => (
        <div key={error} style={{ marginBottom: 12 }}>
          <ErrorBanner message={error} onRetry={() => {
            jobsState.refresh()
            nodesState.refresh()
            costState.refresh()
          }} />
        </div>
      ))}
      {refreshing && !jobsState.data && !nodesState.data && <LoadingState />}

      <section className="metric-grid" aria-label="Broker summary">
        <MetricCard
          label="Total jobs"
          value={String(jobs.length)}
          caption="All recorded submissions"
          icon={<ListChecks size={16} />}
          tone="violet"
        />
        <MetricCard
          label="Running"
          value={String(jobs.filter((job) => job.status === 'running').length)}
          caption="Currently using GPU capacity"
          icon={<Workflow size={16} />}
          tone="green"
        />
        <MetricCard
          label="Queued"
          value={String(jobs.filter((job) => job.status === 'queued').length)}
          caption="Waiting for an eligible node"
          icon={<Timer size={16} />}
          tone="amber"
        />
        <MetricCard
          label="Failed"
          value={String(jobs.filter((job) => job.status === 'failed').length)}
          caption="Jobs that ended unsuccessfully"
          icon={<AlertTriangle size={16} />}
          tone="red"
        />
        <MetricCard
          label="Total nodes"
          value={String(nodes.length)}
          caption={`${activeNodes} launching or ready`}
          icon={<Cpu size={16} />}
          tone="blue"
        />
        <MetricCard
          label="Total cost"
          value={formatCurrency(costState.data?.total_cost)}
          caption="Accrued through current simulated time"
          icon={<CircleDollarSign size={16} />}
          tone="green"
        />
        <MetricCard
          label="Ready GPU use"
          value={`${(() => {
            const ready = nodes.filter((node) => node.status === 'ready')
            const total = ready.reduce((sum, node) => sum + node.total_gpus, 0)
            const used = ready.reduce((sum, node) => sum + node.allocated_gpus, 0)
            return total ? Math.round((used / total) * 100) : 0
          })()}%`}
          caption="Allocated GPUs divided by ready-node GPUs"
          icon={<Cpu size={16} />}
          tone="violet"
        />
      </section>

      {lastAdvancedAt && (
        <div className="alert alert-info" style={{ marginBottom: 16 }}>
          Simulated clock advanced to {formatDate(lastAdvancedAt)} UTC.
        </div>
      )}

      <div className="dashboard-grid">
        <div className="stack">
          <RecentJobs jobs={jobs} />
          <SimulatorControl onAdvanced={onAdvanced} />
        </div>
        <div className="stack">
          <GpuUtilization nodes={nodes} />
          <section className="card">
            <div className="card-header">
              <div>
                <h2 className="card-title">Cost snapshot</h2>
                <p className="card-description">Accumulated simulated provider charges</p>
              </div>
              <CircleDollarSign size={16} color="#2a9a70" />
            </div>
            <div className="card-body">
              {costState.loading && !costState.data ? (
                <LoadingState label="Loading cost report…" />
              ) : (
                <>
                  <div className="summary-value">
                    {formatCurrency(costState.data?.total_cost)}
                  </div>
                  <div className="detail-row" style={{ marginTop: 10 }}>
                    <span>Job compute</span>
                    <strong>{formatCurrency(costState.data?.job_compute_cost)}</strong>
                  </div>
                  <div className="detail-row" style={{ marginTop: 8 }}>
                    <span>Idle node charges</span>
                    <strong>{formatCurrency(costState.data?.idle_node_cost)}</strong>
                  </div>
                  <div className="detail-row" style={{ marginTop: 8 }}>
                    <span>GPU-hours</span>
                    <strong>{(costState.data?.total_gpu_hours ?? 0).toFixed(2)}</strong>
                  </div>
                </>
              )}
              <Link className="docs-link" style={{ marginTop: 16 }} to="/cost">
                Open cost report <ArrowUpRight size={12} />
              </Link>
            </div>
          </section>
        </div>
      </div>
    </>
  )
}
