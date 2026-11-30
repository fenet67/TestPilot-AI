import { useCallback, useEffect, useRef, useState } from 'react'

import { fetchHealth, type HealthResponse } from '@/lib/api'

export type HealthState =
  | { state: 'checking' }
  | { state: 'online'; health: HealthResponse; checkedAt: Date }
  | { state: 'offline'; message: string }

const POLL_INTERVAL_MS = 30_000

/**
 * Polls `/health` so the header always reflects the backend it is talking to.
 * A failed poll leaves the last known answer in place only for the duration of
 * that poll — the banner is the source of truth, not a stale success.
 */
export function useHealth() {
  const [state, setState] = useState<HealthState>({ state: 'checking' })
  const [attempt, setAttempt] = useState(0)
  const requestRef = useRef<AbortController | null>(null)

  const refresh = useCallback(() => setAttempt((value) => value + 1), [])

  useEffect(() => {
    requestRef.current?.abort()
    const controller = new AbortController()
    requestRef.current = controller

    async function check() {
      try {
        const health = await fetchHealth(controller.signal)
        if (!controller.signal.aborted) {
          setState({ state: 'online', health, checkedAt: new Date() })
        }
      } catch (error) {
        if (controller.signal.aborted) return
        setState({
          state: 'offline',
          message: error instanceof Error ? error.message : 'Unknown network error',
        })
      }
    }

    void check()
    const timer = window.setInterval(() => void check(), POLL_INTERVAL_MS)

    return () => {
      controller.abort()
      window.clearInterval(timer)
    }
  }, [attempt])

  return { state, refresh }
}
