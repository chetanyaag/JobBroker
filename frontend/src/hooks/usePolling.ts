import axios from 'axios'
import { useCallback, useEffect, useRef, useState } from 'react'
import { getApiErrorMessage } from '../services/api'

interface PollingState<T> {
  data: T | null
  loading: boolean
  error: string | null
  refresh: () => void
}

export function usePolling<T>(
  fetcher: (signal: AbortSignal) => Promise<T>,
  intervalMs = 5_000,
): PollingState<T> {
  const fetcherRef = useRef(fetcher)
  const [data, setData] = useState<T | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [refreshVersion, setRefreshVersion] = useState(0)
  const refresh = useCallback(() => setRefreshVersion((version) => version + 1), [])

  useEffect(() => {
    fetcherRef.current = fetcher
  }, [fetcher])

  useEffect(() => {
    let active = true
    let timeoutId: number | undefined
    let controller: AbortController | undefined

    const poll = async () => {
      controller = new AbortController()
      try {
        const result = await fetcherRef.current(controller.signal)
        if (active) {
          setData(result)
          setError(null)
        }
      } catch (requestError) {
        if (active && !axios.isCancel(requestError)) {
          setError(getApiErrorMessage(requestError))
        }
      } finally {
        if (active) {
          setLoading(false)
          timeoutId = window.setTimeout(poll, intervalMs)
        }
      }
    }

    void poll()
    return () => {
      active = false
      if (timeoutId !== undefined) window.clearTimeout(timeoutId)
      controller?.abort()
    }
  }, [intervalMs, refreshVersion])

  return { data, loading, error, refresh }
}
