/**
 * Typed client for the TestPilot AI API.
 *
 * The types below mirror `backend/app/schemas/*.py`. They are written by hand
 * because there is no generated OpenAPI client yet; when one is introduced this
 * file is the only place that changes.
 */

export const API_BASE_URL: string = import.meta.env.VITE_API_BASE_URL ?? 'http://127.0.0.1:8000'

const API_PREFIX = '/api/v1'

export type SessionStatus =
  | 'created'
  | 'queued'
  | 'running'
  | 'completed'
  | 'failed'
  | 'cancelled'

export type SessionLimits = {
  max_steps: number
  max_duration_seconds: number
}

export type Session = {
  id: string
  url: string
  objective: string
  status: SessionStatus
  limits: SessionLimits
  created_at: string
  updated_at: string
}

export type PlanCaseStatus = 'pending' | 'passed' | 'failed' | 'skipped'
export type PlanStatus = 'pending' | 'partial' | 'passed' | 'failed'
export type FailureClass = 'application_bug' | 'test_assumption' | 'automation_error'
export type CasePriority = 'high' | 'medium' | 'low'

/** One planned case with its stored verdict and, for a failed case, its analysis. */
export type PlannedCase = {
  case_id: string
  position: number
  title: string
  goal: string
  expected_outcome: string
  priority: CasePriority
  status: PlanCaseStatus
  evidence_step_indexes: number[]
  note: string | null
  evaluated_at: string | null
  failure_class: FailureClass | null
  failure_explanation: string | null
  failure_analyzed_at: string | null
}

/** The latest stored plan of a session. */
export type SessionPlan = {
  session_id: string
  plan_id: string
  version: number
  status: PlanStatus
  model: string
  evaluated_by_model: string | null
  plan: { summary: string; test_cases: PlannedCase[] }
  knowledge_note_titles: string[]
  created_at: string
}

export type BugSeverity = 'critical' | 'high' | 'medium' | 'low'

/** One stored bug report, built from an analysed application-bug case. */
export type BugReport = {
  id: string
  session_id: string
  plan_id: string
  case_id: string
  position: number
  title: string
  severity: BugSeverity
  expected_behavior: string
  actual_behavior: string
  reproduction_steps: string[]
  evidence_step_indexes: number[]
  analysis: string
  created_at: string
}

/** The reports stored for a session's latest plan. */
export type SessionBugReports = {
  session_id: string
  plan_id: string
  version: number
  reports: BugReport[]
}

export type ConsoleEntry = { source: 'console' | 'pageerror'; text: string }

export type FailedRequest = {
  url: string
  method: string
  status: number | null
  failure: string | null
}

export type PageObservation = {
  requested_url: string
  final_url: string
  status: number | null
  duration_ms: number
  dom: {
    title: string
    headings: string[]
    buttons: string[]
    links: string[]
    inputs: string[]
    text_excerpt: string
  }
  console_errors: ConsoleEntry[]
  failed_requests: FailedRequest[]
}

/** One recorded step: what was done, and what the browser showed afterwards. */
export type SessionStep = {
  index: number
  action: 'observe' | 'click' | 'fill' | 'press'
  target: string | null
  value_length: number | null
  duration_ms: number
  observation: PageObservation | null
  error: string | null
  case_id: string | null
  created_at: string
}

export type SessionCreatePayload = {
  url: string
  objective: string
  limits: SessionLimits
}

export type HealthResponse = {
  status: 'ok' | 'degraded'
  service: string
  version: string
  environment: string
}

/** An HTTP or transport failure, with the server's `detail` already flattened. */
export class ApiError extends Error {
  readonly status: number | null
  readonly detail: string

  constructor(message: string, status: number | null = null, detail = message) {
    super(message)
    this.name = 'ApiError'
    this.status = status
    this.detail = detail
  }
}

/** FastAPI returns `{detail: string}` for refusals and `{detail: [...items]}` for 422s. */
function readDetail(body: unknown): string | null {
  if (!body || typeof body !== 'object' || !('detail' in body)) return null

  const detail = (body as { detail: unknown }).detail
  if (typeof detail === 'string') return detail

  if (Array.isArray(detail)) {
    const messages = detail
      .map((item) => {
        if (!item || typeof item !== 'object') return null
        const entry = item as { loc?: unknown; msg?: unknown }
        const field = Array.isArray(entry.loc) ? entry.loc.filter((p) => p !== 'body').join('.') : ''
        const text = typeof entry.msg === 'string' ? entry.msg : 'Invalid value'
        return field ? `${field}: ${text}` : text
      })
      .filter((message): message is string => message !== null)

    if (messages.length > 0) return messages.join('; ')
  }

  return null
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  let response: Response

  try {
    response = await fetch(`${API_BASE_URL}${API_PREFIX}${path}`, {
      ...init,
      headers: {
        Accept: 'application/json',
        ...(init?.body ? { 'Content-Type': 'application/json' } : {}),
        ...init?.headers,
      },
    })
  } catch (error) {
    if (error instanceof DOMException && error.name === 'AbortError') throw error
    throw new ApiError(
      `Cannot reach the API at ${API_BASE_URL}. Is the backend running?`,
      null,
      'network_error',
    )
  }

  if (!response.ok) {
    let detail: string | null = null
    try {
      detail = readDetail(await response.json())
    } catch {
      detail = null
    }
    throw new ApiError(
      detail ?? `The API answered with HTTP ${response.status}.`,
      response.status,
      detail ?? 'http_error',
    )
  }

  return (await response.json()) as T
}

export function fetchHealth(signal?: AbortSignal): Promise<HealthResponse> {
  return request<HealthResponse>('/health', { signal })
}

export function fetchSessions(signal?: AbortSignal): Promise<Session[]> {
  return request<Session[]>('/sessions', { signal })
}

export function createSession(payload: SessionCreatePayload): Promise<Session> {
  return request<Session>('/sessions', {
    method: 'POST',
    body: JSON.stringify(payload),
  })
}

/** The latest stored plan; a session that was never planned answers `404`. */
export function fetchPlan(sessionId: string, signal?: AbortSignal): Promise<SessionPlan> {
  return request<SessionPlan>(`/sessions/${sessionId}/plan`, { signal })
}

export function fetchSteps(sessionId: string, signal?: AbortSignal): Promise<SessionStep[]> {
  return request<SessionStep[]>(`/sessions/${sessionId}/steps`, { signal })
}

/** The stored bug reports; empty until `POST /plan/bug-reports` has run. */
export function fetchBugReports(
  sessionId: string,
  signal?: AbortSignal,
): Promise<SessionBugReports> {
  return request<SessionBugReports>(`/sessions/${sessionId}/plan/bug-reports`, { signal })
}

export type EvaluationCheckStatus = 'passed' | 'failed' | 'not_applicable'

export type EvaluationCheck = {
  id: string
  title: string
  status: EvaluationCheckStatus
  checked: number
  failures: number
  detail: string
}

export type SessionEvaluation = {
  session_id: string
  url: string
  objective: string
  session_status: SessionStatus
  plan_status: PlanStatus | null
  plan_version: number | null
  cases: number
  passed: number
  failed: number
  skipped: number
  pending: number
  pass_rate: number | null
  analysed_failures: number
  bug_reports: number
  steps: number
  knowledge_notes: number
  check_failures: number
}

export type EvaluationTotals = {
  sessions: number
  planned_sessions: number
  evaluated_plans: number
  grounded_plans: number
  cases: number
  passed: number
  failed: number
  skipped: number
  pending: number
  pass_rate: number | null
  application_bugs: number
  test_assumptions: number
  automation_errors: number
  unanalysed_failures: number
  bug_reports: number
  steps: number
}

export type EvaluationSummary = {
  generated_at: string
  totals: EvaluationTotals
  checks: EvaluationCheck[]
  sessions: SessionEvaluation[]
}

/** Outcome totals and consistency checks over every stored session's latest plan. */
export function fetchEvaluation(signal?: AbortSignal): Promise<EvaluationSummary> {
  return request<EvaluationSummary>('/evaluation', { signal })
}
