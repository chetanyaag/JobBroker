import { AlertCircle, RefreshCw } from 'lucide-react'

interface ErrorBannerProps {
  message: string
  onRetry?: () => void
}

export function ErrorBanner({ message, onRetry }: ErrorBannerProps) {
  return (
    <div className="alert" role="alert">
      <AlertCircle size={15} aria-hidden="true" />
      <span>{message}</span>
      {onRetry && (
        <button type="button" onClick={onRetry}>
          Retry
        </button>
      )}
    </div>
  )
}

interface LoadingStateProps {
  label?: string
}

export function LoadingState({ label = 'Loading data…' }: LoadingStateProps) {
  return (
    <div className="loading-row" role="status">
      <span className="spinner" aria-hidden="true" />
      {label}
    </div>
  )
}

interface EmptyStateProps {
  title: string
  message: string
}

export function EmptyState({ title, message }: EmptyStateProps) {
  return (
    <div className="empty-state">
      <div>
        <strong>{title}</strong>
        <span>{message}</span>
      </div>
    </div>
  )
}

export function RefreshButton({
  onClick,
  label = 'Refresh',
}: {
  onClick: () => void
  label?: string
}) {
  return (
    <button className="button button-secondary button-small" onClick={onClick} type="button">
      <RefreshCw size={12} aria-hidden="true" />
      {label}
    </button>
  )
}
