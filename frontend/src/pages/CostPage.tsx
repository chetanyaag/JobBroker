import axios from 'axios'
import {
  Bar,
  BarChart,
  CartesianGrid,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts'
import { useCallback, useEffect, useState } from 'react'
import type { FormEvent } from 'react'
import { ErrorBanner, EmptyState, LoadingState } from '../components/Feedback'
import { PageHeading } from '../components/PageHeading'
import { getApiErrorMessage, getCostReport } from '../services/api'
import type { CostReport } from '../services/types'

function formatCurrency(value: number): string {
  return new Intl.NumberFormat('en-US', {
    style: 'currency',
    currency: 'USD',
    maximumFractionDigits: 2,
  }).format(value)
}

function formatDate(value: string): string {
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return value
  if (date.getUTCFullYear() < 1900) return 'All recorded history'
  return new Intl.DateTimeFormat(undefined, {
    year: 'numeric',
    month: 'short',
    day: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
    timeZone: 'UTC',
  }).format(date) + ' UTC'
}

function dateInputToIso(value: string): string | undefined {
  if (!value) return undefined
  const date = new Date(value)
  return Number.isNaN(date.getTime()) ? undefined : date.toISOString()
}

export function CostPage() {
  const [report, setReport] = useState<CostReport | null>(null)
  const [startTime, setStartTime] = useState('')
  const [endTime, setEndTime] = useState('')
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [hasLoaded, setHasLoaded] = useState(false)

  const loadReport = useCallback(async (start = '', end = '') => {
    setLoading(true)
    setError(null)
    try {
      const result = await getCostReport({
        start_time: dateInputToIso(start),
        end_time: dateInputToIso(end),
      })
      setReport(result)
      setHasLoaded(true)
    } catch (requestError) {
      setError(getApiErrorMessage(requestError))
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    const controller = new AbortController()
    void getCostReport({}, controller.signal)
      .then((result) => {
        setReport(result)
        setHasLoaded(true)
      })
      .catch((requestError: unknown) => {
        if (!axios.isCancel(requestError)) {
          setError(getApiErrorMessage(requestError))
        }
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoading(false)
      })
    return () => controller.abort()
  }, [])

  const handleSubmit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    if (startTime && endTime && new Date(startTime) > new Date(endTime)) {
      setError('Start time must be earlier than or equal to end time.')
      return
    }
    void loadReport(startTime, endTime)
  }

  const rows = report
    ? Object.entries(report.by_team).map(([team, values]) => ({
        team,
        cost: values.cost,
        gpuHours: values.gpu_hours,
        jobCost: values.job_compute_cost,
        idleCost: values.idle_node_cost,
      }))
    : []

  return (
    <>
      <PageHeading
        eyebrow="Spend visibility"
        title="Cost report"
        description="Review provider charges and requested GPU-hours by team."
      />

      <section className="card">
        <div className="card-header">
          <div>
            <h2 className="card-title">Report window</h2>
            <p className="card-description">
              Date inputs use your local time; results display in UTC. Leave dates
              blank to include all recorded history through simulated now.
            </p>
          </div>
        </div>
        <form className="card-body" onSubmit={handleSubmit}>
          <div className="report-controls">
            <label className="field">
              Start time
              <input
                className="input"
                onChange={(event) => setStartTime(event.target.value)}
                type="datetime-local"
                value={startTime}
              />
            </label>
            <label className="field">
              End time
              <input
                className="input"
                onChange={(event) => setEndTime(event.target.value)}
                type="datetime-local"
                value={endTime}
              />
            </label>
            <button className="button" disabled={loading} type="submit">
              {loading ? 'Loading…' : 'Run report'}
            </button>
          </div>
        </form>
      </section>

      {error && (
        <div style={{ marginTop: 15 }}>
          <ErrorBanner message={error} onRetry={() => void loadReport(startTime, endTime)} />
        </div>
      )}
      {loading && !hasLoaded ? (
        <div className="card" style={{ marginTop: 17 }}>
          <LoadingState label="Loading cost report…" />
        </div>
      ) : report ? (
        <>
          <p className="subtle" style={{ margin: '14px 0 0' }}>
            Window: {formatDate(report.start_time)} — {formatDate(report.end_time)}
          </p>
          <section className="cost-summary" aria-label="Cost summary">
            <article className="card summary-tile">
              <div className="summary-label">Total cost</div>
              <div className="summary-value">{formatCurrency(report.total_cost)}</div>
              <div className="summary-note">All provider charges in this window</div>
            </article>
            <article className="card summary-tile">
              <div className="summary-label">GPU-hours</div>
              <div className="summary-value">{report.total_gpu_hours.toFixed(2)}</div>
              <div className="summary-note">Requested GPUs multiplied by job runtime</div>
            </article>
            <article className="card summary-tile">
              <div className="summary-label">Job / idle charges</div>
              <div className="summary-value" style={{ fontSize: 20 }}>
                {formatCurrency(report.job_compute_cost)} / {formatCurrency(report.idle_node_cost)}
              </div>
              <div className="summary-note">Node runtime with jobs / no running jobs</div>
            </article>
          </section>

          <div className="chart-grid">
            <section className="card">
              <div className="card-header">
                <div>
                  <h2 className="card-title">Cost by team</h2>
                  <p className="card-description">Includes idle cost attributed to each team</p>
                </div>
              </div>
              {rows.length === 0 ? (
                <EmptyState title="No cost data" message="No billed nodes overlap this window." />
              ) : (
                <div className="chart-container">
                  <ResponsiveContainer width="100%" height="100%">
                    <BarChart data={rows} margin={{ top: 8, right: 12, left: 2, bottom: 8 }}>
                      <CartesianGrid stroke="#eef0f5" strokeDasharray="3 3" vertical={false} />
                      <XAxis dataKey="team" tick={{ fill: '#858fa1', fontSize: 10 }} axisLine={false} tickLine={false} />
                      <YAxis tick={{ fill: '#9aa3b1', fontSize: 9 }} axisLine={false} tickLine={false} tickFormatter={(value: number) => `$${value}`} />
                      <Tooltip formatter={(value) => [formatCurrency(Number(value)), 'Cost']} />
                      <Bar dataKey="cost" name="Cost" fill="#666fe0" radius={[5, 5, 0, 0]} maxBarSize={42} />
                    </BarChart>
                  </ResponsiveContainer>
                </div>
              )}
            </section>

            <section className="card">
              <div className="card-header">
                <div>
                  <h2 className="card-title">GPU-hours by team</h2>
                  <p className="card-description">Based on GPUs requested by running jobs</p>
                </div>
              </div>
              {rows.length === 0 ? (
                <EmptyState title="No GPU-hour data" message="No completed or running compute in this window." />
              ) : (
                <div className="chart-container">
                  <ResponsiveContainer width="100%" height="100%">
                    <BarChart data={rows} margin={{ top: 8, right: 12, left: 2, bottom: 8 }}>
                      <CartesianGrid stroke="#eef0f5" strokeDasharray="3 3" vertical={false} />
                      <XAxis dataKey="team" tick={{ fill: '#858fa1', fontSize: 10 }} axisLine={false} tickLine={false} />
                      <YAxis tick={{ fill: '#9aa3b1', fontSize: 9 }} axisLine={false} tickLine={false} />
                      <Tooltip formatter={(value) => [`${Number(value).toFixed(2)} GPU-hours`, 'GPU-hours']} />
                      <Bar dataKey="gpuHours" name="GPU-hours" fill="#43ad87" radius={[5, 5, 0, 0]} maxBarSize={42} />
                    </BarChart>
                  </ResponsiveContainer>
                </div>
              )}
            </section>
          </div>

          <section className="card" style={{ marginTop: 17 }}>
            <div className="card-header">
              <div>
                <h2 className="card-title">Team breakdown</h2>
                <p className="card-description">Idle node cost is charged to the node’s last team.</p>
              </div>
            </div>
            {rows.length === 0 ? (
              <EmptyState title="No teams in this window" message="Try a wider report window." />
            ) : (
              <div className="table-wrap">
                <table className="data-table">
                  <thead>
                    <tr>
                      <th>Team</th>
                      <th>Total cost</th>
                      <th>Job compute</th>
                      <th>Idle node</th>
                      <th>GPU-hours</th>
                    </tr>
                  </thead>
                  <tbody>
                    {rows.sort((left, right) => right.cost - left.cost).map((row) => (
                      <tr key={row.team}>
                        <td className="primary-cell">{row.team}</td>
                        <td>{formatCurrency(row.cost)}</td>
                        <td>{formatCurrency(row.jobCost)}</td>
                        <td>{formatCurrency(row.idleCost)}</td>
                        <td>{row.gpuHours.toFixed(2)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </section>
        </>
      ) : !error ? (
        <div className="card" style={{ marginTop: 17 }}>
          <EmptyState title="No report loaded" message="Choose a time window and run the report." />
        </div>
      ) : null}
    </>
  )
}
