import { useCallback, useEffect, useState } from 'react'

import { fetchEvaluation, type EvaluationSummary } from '@/lib/api'

export type EvaluationState =
  | { status: 'loading' }
  | { status: 'error'; error: string }
  | { status: 'ready'; summary: EvaluationSummary }

/**
 * Loads the stored-result evaluation.
 *
 * The evaluation is read-only: it reads rows the API already stored and calls no
 * model. A reload shows the loading state again because the summary is recomputed
 * from the current rows on each call.
 */
export function useEvaluation() {
  const [state, setState] = useState<EvaluationState>({ status: 'loading' })
  const [nonce, setNonce] = useState(0)

  useEffect(() => {
    const controller = new AbortController()

    async function load() {
      try {
        const summary = await fetchEvaluation(controller.signal)
        if (!controller.signal.aborted) setState({ status: 'ready', summary })
      } catch (error) {
        if (controller.signal.aborted) return
        setState({
          status: 'error',
          error: error instanceof Error ? error.message : 'Unknown network error',
        })
      }
    }

    void load()

    return () => controller.abort()
  }, [nonce])

  const reload = useCallback(() => {
    setState({ status: 'loading' })
    setNonce((value) => value + 1)
  }, [])

  return { state, reload }
}
