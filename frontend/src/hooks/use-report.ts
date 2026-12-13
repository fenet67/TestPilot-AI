import { useCallback, useEffect, useState } from 'react'

import {
  ApiError,
  fetchBugReports,
  fetchPlan,
  fetchSteps,
  type SessionBugReports,
  type SessionPlan,
  type SessionStep,
} from '@/lib/api'

export type ReportState =
  | { status: 'idle' }
  | { status: 'loading' }
  | { status: 'missing' }
  | { status: 'error'; error: string }
  | { status: 'ready'; plan: SessionPlan; steps: SessionStep[]; bugReports: SessionBugReports }

type Loaded = { sessionId: string; state: ReportState }

/**
 * Loads the stored plan and steps of one session.
 *
 * A report is read-only: it never asks the model and never touches the page. A `404`
 * on the plan is its own state, because "this session was never planned" is an
 * expected answer, not a failure.
 *
 * The answer is tagged with the session it belongs to, so a new selection reads as
 * `loading` without a state update during the effect.
 */
export function useReport(sessionId: string | null) {
  const [loaded, setLoaded] = useState<Loaded | null>(null)
  const [nonce, setNonce] = useState(0)

  useEffect(() => {
    if (!sessionId) return

    const id = sessionId
    const controller = new AbortController()

    async function load() {
      try {
        const [plan, steps, bugReports] = await Promise.all([
          fetchPlan(id, controller.signal),
          fetchSteps(id, controller.signal),
          fetchBugReports(id, controller.signal),
        ])
        if (!controller.signal.aborted)
          setLoaded({ sessionId: id, state: { status: 'ready', plan, steps, bugReports } })
      } catch (error) {
        if (controller.signal.aborted) return
        if (error instanceof ApiError && error.status === 404) {
          setLoaded({ sessionId: id, state: { status: 'missing' } })
          return
        }
        setLoaded({
          sessionId: id,
          state: {
            status: 'error',
            error: error instanceof Error ? error.message : 'Unknown network error',
          },
        })
      }
    }

    void load()

    return () => controller.abort()
  }, [sessionId, nonce])

  const reload = useCallback(() => setNonce((value) => value + 1), [])

  const state: ReportState = !sessionId
    ? { status: 'idle' }
    : loaded && loaded.sessionId === sessionId
      ? loaded.state
      : { status: 'loading' }

  return { state, reload }
}
