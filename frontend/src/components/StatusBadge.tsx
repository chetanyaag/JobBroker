import type { JobStatus, NodeStatus, Priority } from '../services/types'

interface StatusBadgeProps {
  status: JobStatus | NodeStatus | Priority
}

export function StatusBadge({ status }: StatusBadgeProps) {
  return (
    <span className={`status-pill status-${status}`}>
      {status}
    </span>
  )
}
