import { useCallback, useEffect, useRef, useState } from 'react'

import { fetchSessions, type Session } from '@/lib/api'

export type SessionsState = {
  /** `loading` only before the first answer; a refresh keeps the rows visible. */
  status: 'loading' | 'ready' | 'error'
  sessions: Session[]
  error: string | null
}

const INITIAL_STATE: SessionsState = { status: 'loading', sessions: [], error: null }

/** A network attempt, resolved to data or a message so callers never throw. */
type LoadResult = { ok: true; sessions: Session[] } | { ok: false; error: string }

async function loadSessions(signal: AbortSignal): Promise<LoadResult> {
  try {
    return { ok: true, sessions: await fetchSessions(signal) }
  } catch (error) {
    return { ok: false, error: error instanceof Error ? error.message : 'Unknown network error' }
  }
}

/** Loads the session list, with a manual refresh and a local insert. */
export function useSessions() {
  const [state, setState] = useState<SessionsState>(INITIAL_STATE)
  const [isRefreshing, setIsRefreshing] = useState(true)
  const requestRef = useRef<AbortController | null>(null)

  const commit = useCallback((result: LoadResult) => {
    setState((previous) =>
      result.ok
        ? { status: 'ready', sessions: result.sessions, error: null }
        : {
            // Keep the rows a failed refresh could not replace; only the first
            // failure, when there is nothing on screen, becomes the panel state.
            status: previous.sessions.length > 0 ? 'ready' : 'error',
            sessions: previous.sessions,
            error: result.error,
          },
    )
  }, [])

  const settle = useCallback((controller: AbortController) => {
    if (requestRef.current !== controller) return
    requestRef.current = null
    setIsRefreshing(false)
  }, [])

  useEffect(() => {
    const controller = new AbortController()
    requestRef.current = controller

    async function initialLoad() {
      const result = await loadSessions(controller.signal)
      if (controller.signal.aborted) return
      commit(result)
    }

    void initialLoad().finally(() => settle(controller))

    return () => {
      controller.abort()
      if (requestRef.current === controller) requestRef.current = null
    }
  }, [commit, settle])

  const refresh = useCallback(async () => {
    requestRef.current?.abort()
    const controller = new AbortController()
    requestRef.current = controller
    setIsRefreshing(true)

    try {
      const result = await loadSessions(controller.signal)
      if (!controller.signal.aborted) commit(result)
    } finally {
      settle(controller)
    }
  }, [commit, settle])

  /** Insert a session the server just created, newest first, without a round trip. */
  const addSession = useCallback((session: Session) => {
    setState((previous) => ({
      status: 'ready',
      sessions: [session, ...previous.sessions],
      error: null,
    }))
  }, [])

  return { state, isRefreshing, refresh, addSession }
}
