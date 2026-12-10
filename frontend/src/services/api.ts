import axios, { type AxiosRequestConfig } from 'axios'
import type {
  AdvanceResponse,
  CostQuery,
  CostReport,
  GpuNode,
  Job,
  JobDetail,
  SubmitJobRequest,
} from './types'

const api = axios.create({
  baseURL: import.meta.env.VITE_API_BASE_URL || '/api',
  timeout: 15_000,
  headers: { 'Content-Type': 'application/json' },
})

export function getApiErrorMessage(error: unknown): string {
  if (axios.isAxiosError(error)) {
    const detail: unknown = error.response?.data?.detail
    if (typeof detail === 'string') return detail
    if (Array.isArray(detail)) {
      return detail
        .map((item) => {
          if (typeof item === 'object' && item !== null && 'msg' in item) {
            return String(item.msg)
          }
          return String(item)
        })
        .join('; ')
    }
    if (error.code === 'ECONNABORTED') {
      return 'The broker API took too long to respond. Please try again.'
    }
    if (!error.response) {
      return 'Cannot reach the broker API. Check that the backend is running.'
    }
    return `Request failed (${error.response.status}). Please try again.`
  }
  return error instanceof Error ? error.message : 'An unexpected error occurred.'
}

export async function listJobs(signal?: AbortSignal): Promise<Job[]> {
  const response = await api.get<Job[]>('/jobs', { signal })
  return response.data
}

export async function getJob(
  jobId: string,
  signal?: AbortSignal,
): Promise<JobDetail> {
  const response = await api.get<JobDetail>(`/jobs/${encodeURIComponent(jobId)}`, {
    signal,
  })
  return response.data
}

export async function submitJob(
  payload: SubmitJobRequest,
): Promise<Job> {
  const response = await api.post<Job>('/jobs', payload)
  return response.data
}

export async function cancelJob(jobId: string): Promise<Job> {
  const response = await api.post<Job>(
    `/jobs/${encodeURIComponent(jobId)}/cancel`,
  )
  return response.data
}

export async function listQueue(signal?: AbortSignal): Promise<Job[]> {
  const response = await api.get<Job[]>('/queue', { signal })
  return response.data
}

export async function listNodes(signal?: AbortSignal): Promise<GpuNode[]> {
  const response = await api.get<GpuNode[]>('/nodes', { signal })
  return response.data
}

export async function getCostReport(
  query: CostQuery = {},
  signal?: AbortSignal,
): Promise<CostReport> {
  const config: AxiosRequestConfig = { params: query, signal }
  const response = await api.get<CostReport>('/cost', config)
  return response.data
}

export async function advanceSimulation(
  minutes: number,
): Promise<AdvanceResponse> {
  const response = await api.post<AdvanceResponse>('/simulator/advance', {
    minutes,
  })
  return response.data
}
