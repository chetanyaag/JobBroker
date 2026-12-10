export type JobStatus =
  | 'queued'
  | 'running'
  | 'succeeded'
  | 'failed'
  | 'cancelled'

export type Priority = 'low' | 'normal' | 'high'

export interface Job {
  id: string
  team: string
  requested_gpus: number
  estimated_minutes: number
  priority: Priority
  status: JobStatus
  node_id: string | null
  submitted_at: string
  started_at: string | null
  completed_at: string | null
}

export interface JobEvent {
  event_type: string
  timestamp: string
  details: string
}

export interface JobDetail extends Job {
  events: JobEvent[]
}

export type NodeStatus =
  | 'launching'
  | 'ready'
  | 'failed'
  | 'terminating'
  | 'terminated'

export interface GpuNode {
  id: string
  node_type: string
  total_gpus: number
  allocated_gpus: number
  reserved_gpus: number
  status: NodeStatus
  assigned_team: string | null
  launched_at: string
  ready_at: string | null
  idle_since: string | null
  hourly_price: number
  interruptible: boolean
}

export interface TeamCost {
  cost: number
  gpu_hours: number
  job_compute_cost: number
  idle_node_cost: number
}

export interface CostReport {
  start_time: string
  end_time: string
  team_filter: string | null
  total_cost: number
  total_gpu_hours: number
  job_compute_cost: number
  idle_node_cost: number
  by_team: Record<string, TeamCost>
}

export interface AdvanceResponse {
  simulated_time: string
  processed_events: number
}

export interface SubmitJobRequest {
  team: string
  requested_gpus: 1 | 2 | 4 | 8
  estimated_minutes: number
  priority: Priority
  idempotency_key: string
}

export interface CostQuery {
  start_time?: string
  end_time?: string
  team?: string
}
