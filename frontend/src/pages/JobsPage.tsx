import {
  Check,
  Eye,
  Plus,
  Search,
  X,
} from 'lucide-react'
import { useCallback, useMemo, useState } from 'react'
import type { FormEvent } from 'react'
import { ErrorBanner, EmptyState, LoadingState, RefreshButton } from '../components/Feedback'
import { PageHeading } from '../components/PageHeading'
import { StatusBadge } from '../components/StatusBadge'
import { usePolling } from '../hooks/usePolling'
import {
  cancelJob,
  getApiErrorMessage,
  getJob,
  listJobs,
  submitJob,
} from '../services/api'
import type {
  Job,
  JobDetail,
  JobStatus,
  Priority,
  SubmitJobRequest,
} from '../services/types'

const jobStatuses: Array<'all' | JobStatus> = [
  'all',
  'queued',
  'running',
  'succeeded',
  'failed',
  'cancelled',
]
const EMPTY_JOBS: Job[] = []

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

function eventDetails(value: string): string {
  try {
    const parsed: unknown = JSON.parse(value)
    if (typeof parsed === 'object' && parsed !== null) {
      return Object.entries(parsed)
        .map(([key, item]) => `${key.replaceAll('_', ' ')}: ${String(item)}`)
        .join(' · ')
    }
    return String(parsed)
  } catch {
    return value
  }
}

function JobDetailsModal({
  job,
  loading,
  error,
  onClose,
}: {
  job: JobDetail | null
  loading: boolean
  error: string | null
  onClose: () => void
}) {
  return (
    <div className="modal-backdrop" onMouseDown={(event) => {
      if (event.target === event.currentTarget) onClose()
    }}>
      <section
        aria-labelledby="job-details-title"
        aria-modal="true"
        className="modal"
        role="dialog"
      >
        <div className="card-header">
          <div>
            <h2 className="card-title" id="job-details-title">Job details</h2>
            {job && <p className="card-description mono">{job.id}</p>}
          </div>
          <button
            aria-label="Close job details"
            className="button button-ghost button-small"
            onClick={onClose}
            type="button"
          >
            <X size={15} />
          </button>
        </div>
        <div className="card-body">
          {loading && <LoadingState label="Loading job details…" />}
          {error && <ErrorBanner message={error} />}
          {job && (
            <>
              <div className="form-grid" style={{ marginBottom: 19 }}>
                <div className="detail-row"><span>Team</span><strong>{job.team}</strong></div>
                <div className="detail-row"><span>Status</span><StatusBadge status={job.status} /></div>
                <div className="detail-row"><span>Node</span><strong className="mono">{job.node_id ?? 'Not assigned'}</strong></div>
                <div className="detail-row"><span>Priority</span><strong>{job.priority}</strong></div>
              </div>
              <h3 className="card-title" style={{ marginBottom: 10 }}>Event history</h3>
              {job.events.length === 0 ? (
                <p className="subtle">No events recorded.</p>
              ) : (
                <div className="event-list">
                  {job.events.map((event, index) => (
                    <div className="event-row" key={`${event.event_type}-${event.timestamp}-${index}`}>
                      <div>
                        <strong>{event.event_type.replaceAll('_', ' ')}</strong>
                        {event.details !== '{}' && (
                          <div className="subtle" style={{ marginTop: 4 }}>
                            {eventDetails(event.details)}
                          </div>
                        )}
                      </div>
                      <time>{formatDate(event.timestamp)} UTC</time>
                    </div>
                  ))}
                </div>
              )}
            </>
          )}
        </div>
      </section>
    </div>
  )
}

export function JobsPage() {
  const fetchJobs = useCallback((signal: AbortSignal) => listJobs(signal), [])
  const { data: jobs, loading, error, refresh } = usePolling(fetchJobs)
  const [statusFilter, setStatusFilter] = useState<'all' | JobStatus>('all')
  const [teamFilter, setTeamFilter] = useState('all')
  const [search, setSearch] = useState('')
  const [showForm, setShowForm] = useState(false)
  const [team, setTeam] = useState('')
  const [gpus, setGpus] = useState<SubmitJobRequest['requested_gpus']>(1)
  const [estimate, setEstimate] = useState('30')
  const [priority, setPriority] = useState<Priority>('normal')
  const [submitting, setSubmitting] = useState(false)
  const [actionError, setActionError] = useState<string | null>(null)
  const [actionMessage, setActionMessage] = useState<string | null>(null)
  const [details, setDetails] = useState<JobDetail | null>(null)
  const [detailsLoading, setDetailsLoading] = useState(false)
  const [detailsError, setDetailsError] = useState<string | null>(null)
  const [cancellingId, setCancellingId] = useState<string | null>(null)

  const allJobs = jobs ?? EMPTY_JOBS
  const teams = useMemo(
    () => [...new Set(allJobs.map((job) => job.team))].sort(),
    [allJobs],
  )
  const filteredJobs = useMemo(() => {
    const normalizedSearch = search.trim().toLowerCase()
    return [...allJobs]
      .filter((job) => statusFilter === 'all' || job.status === statusFilter)
      .filter((job) => teamFilter === 'all' || job.team === teamFilter)
      .filter(
        (job) =>
          !normalizedSearch ||
          job.id.toLowerCase().includes(normalizedSearch) ||
          job.team.toLowerCase().includes(normalizedSearch),
      )
      .sort((left, right) => right.submitted_at.localeCompare(left.submitted_at))
  }, [allJobs, search, statusFilter, teamFilter])

  const handleSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    const cleanTeam = team.trim()
    const estimateMinutes = Number(estimate)
    if (!cleanTeam) {
      setActionError('Enter a team name.')
      return
    }
    if (!Number.isInteger(estimateMinutes) || estimateMinutes <= 0) {
      setActionError('Estimated duration must be a positive whole number of minutes.')
      return
    }

    setSubmitting(true)
    setActionError(null)
    setActionMessage(null)
    try {
      const submitted = await submitJob({
        team: cleanTeam,
        requested_gpus: gpus,
        estimated_minutes: estimateMinutes,
        priority,
        idempotency_key: crypto.randomUUID(),
      })
      setActionMessage(`Job ${submitted.id.slice(0, 8)} submitted successfully.`)
      setTeam('')
      setShowForm(false)
      refresh()
    } catch (requestError) {
      setActionError(getApiErrorMessage(requestError))
    } finally {
      setSubmitting(false)
    }
  }

  const handleCancel = async (jobId: string) => {
    if (!window.confirm(`Cancel job ${jobId.slice(0, 8)}?`)) return
    setCancellingId(jobId)
    setActionError(null)
    setActionMessage(null)
    try {
      await cancelJob(jobId)
      setActionMessage(`Job ${jobId.slice(0, 8)} was cancelled.`)
      refresh()
    } catch (requestError) {
      setActionError(getApiErrorMessage(requestError))
    } finally {
      setCancellingId(null)
    }
  }

  const showDetails = async (jobId: string) => {
    setDetails(null)
    setDetailsError(null)
    setDetailsLoading(true)
    try {
      setDetails(await getJob(jobId))
    } catch (requestError) {
      setDetailsError(getApiErrorMessage(requestError))
    } finally {
      setDetailsLoading(false)
    }
  }

  return (
    <>
      <PageHeading
        eyebrow="Workload management"
        title="Jobs"
        description="Submit and monitor team workloads in the shared GPU queue."
        actions={
          <>
            <RefreshButton onClick={refresh} label="Refresh" />
            <button
              className="button"
              onClick={() => {
                setActionError(null)
                setShowForm((visible) => !visible)
              }}
              type="button"
            >
              <Plus size={14} />
              Submit job
            </button>
          </>
        }
      />

      {actionError && (
        <div style={{ marginBottom: 13 }}><ErrorBanner message={actionError} /></div>
      )}
      {actionMessage && (
        <div className="alert alert-success" role="status" style={{ marginBottom: 13 }}>
          <Check size={14} />
          {actionMessage}
        </div>
      )}

      {showForm && (
        <section className="card" style={{ marginBottom: 17 }}>
          <div className="card-header">
            <div>
              <h2 className="card-title">Submit a job</h2>
              <p className="card-description">
                The backend assigns a unique idempotency key for this submission.
              </p>
            </div>
            <button
              aria-label="Close submit form"
              className="button button-ghost button-small"
              onClick={() => setShowForm(false)}
              type="button"
            >
              <X size={14} />
            </button>
          </div>
          <form className="card-body" onSubmit={handleSubmit}>
            <div className="form-grid">
              <label className="field">
                Team
                <input
                  autoComplete="off"
                  className="input"
                  maxLength={100}
                  onChange={(event) => setTeam(event.target.value)}
                  placeholder="e.g. vision"
                  required
                  value={team}
                />
              </label>
              <label className="field">
                GPUs required
                <select
                  className="select"
                  onChange={(event) => {
                    const value = Number(event.target.value)
                    if ([1, 2, 4, 8].includes(value)) {
                      setGpus(value as SubmitJobRequest['requested_gpus'])
                    }
                  }}
                  value={gpus}
                >
                  {[1, 2, 4, 8].map((count) => (
                    <option key={count} value={count}>{count} GPU{count > 1 ? 's' : ''}</option>
                  ))}
                </select>
              </label>
              <label className="field">
                Estimated duration (minutes)
                <input
                  className="input"
                  min="1"
                  onChange={(event) => setEstimate(event.target.value)}
                  required
                  step="1"
                  type="number"
                  value={estimate}
                />
              </label>
              <label className="field">
                Priority
                <select
                  className="select"
                  onChange={(event) => setPriority(event.target.value as Priority)}
                  value={priority}
                >
                  <option value="low">Low</option>
                  <option value="normal">Normal</option>
                  <option value="high">High</option>
                </select>
              </label>
            </div>
            <div className="form-actions">
              <button
                className="button button-secondary"
                onClick={() => setShowForm(false)}
                type="button"
              >
                Cancel
              </button>
              <button className="button" disabled={submitting} type="submit">
                {submitting ? 'Submitting…' : 'Submit job'}
              </button>
            </div>
          </form>
        </section>
      )}

      <section className="card">
        <div className="card-header">
          <div>
            <h2 className="card-title">All jobs</h2>
            <p className="card-description">
              {filteredJobs.length} of {allJobs.length} jobs · refreshes every 5 seconds
            </p>
          </div>
          <div className="toolbar">
            <label className="field" style={{ position: 'relative' }}>
              <span className="sr-only">Search jobs</span>
              <Search
                aria-hidden="true"
                size={13}
                style={{ position: 'absolute', top: 10, left: 10, color: '#9aa3b1' }}
              />
              <input
                autoComplete="off"
                aria-label="Search jobs"
                className="input"
                onChange={(event) => setSearch(event.target.value)}
                placeholder="Search ID or team"
                style={{ minHeight: 34, paddingLeft: 29, width: 155 }}
                value={search}
              />
            </label>
            <label className="select-field">
              <span className="sr-only">Filter by team</span>
              <select
                aria-label="Filter by team"
                className="select filter-select"
                onChange={(event) => setTeamFilter(event.target.value)}
                value={teamFilter}
              >
                <option value="all">All teams</option>
                {teams.map((item) => <option key={item} value={item}>{item}</option>)}
              </select>
            </label>
            <label className="select-field">
              <span className="sr-only">Filter by status</span>
              <select
                aria-label="Filter by status"
                className="select filter-select"
                onChange={(event) => setStatusFilter(event.target.value as 'all' | JobStatus)}
                value={statusFilter}
              >
                {jobStatuses.map((status) => (
                  <option key={status} value={status}>
                    {status === 'all' ? 'All statuses' : status}
                  </option>
                ))}
              </select>
            </label>
          </div>
        </div>
        {error && (
          <div style={{ padding: 14 }}><ErrorBanner message={error} onRetry={refresh} /></div>
        )}
        {loading && !jobs ? (
          <LoadingState label="Loading jobs…" />
        ) : filteredJobs.length === 0 ? (
          <EmptyState
            title={allJobs.length ? 'No matching jobs' : 'No jobs yet'}
            message={
              allJobs.length
                ? 'Try changing your filters or search.'
                : 'Use Submit job to add the first workload.'
            }
          />
        ) : (
          <div className="table-wrap">
            <table className="data-table">
              <thead>
                <tr>
                  <th>Job ID</th>
                  <th>Team</th>
                  <th>GPUs</th>
                  <th>Priority</th>
                  <th>Estimate</th>
                  <th>Submitted</th>
                  <th>Status</th>
                  <th>Actions</th>
                </tr>
              </thead>
              <tbody>
                {filteredJobs.map((job) => (
                  <tr key={job.id}>
                    <td className="mono primary-cell" title={job.id}>#{job.id.slice(0, 8)}</td>
                    <td className="primary-cell">{job.team}</td>
                    <td>{job.requested_gpus}</td>
                    <td className={`priority-${job.priority}`}>{job.priority}</td>
                    <td>{job.estimated_minutes} min</td>
                    <td className="muted-cell">{formatDate(job.submitted_at)} UTC</td>
                    <td><StatusBadge status={job.status} /></td>
                    <td>
                      <div className="toolbar">
                        <button
                          aria-label={`View job ${job.id.slice(0, 8)} details`}
                          className="button button-secondary button-small"
                          onClick={() => void showDetails(job.id)}
                          type="button"
                        >
                          <Eye size={12} />
                          Details
                        </button>
                        {['queued', 'running'].includes(job.status) && (
                          <button
                            className="button button-danger button-small"
                            disabled={cancellingId === job.id}
                            onClick={() => void handleCancel(job.id)}
                            type="button"
                          >
                            {cancellingId === job.id ? 'Cancelling…' : 'Cancel'}
                          </button>
                        )}
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>

      {(details || detailsLoading || detailsError) && (
        <JobDetailsModal
          error={detailsError}
          job={details}
          loading={detailsLoading}
          onClose={() => {
            setDetails(null)
            setDetailsError(null)
          }}
        />
      )}
    </>
  )
}
