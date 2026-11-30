import { Loader2, Plus, ShieldCheck } from 'lucide-react'
import { useState, type FormEvent } from 'react'

import { Button } from '@/components/ui/button'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Textarea } from '@/components/ui/textarea'
import { ApiError, createSession, type Session, type SessionCreatePayload } from '@/lib/api'

type FieldErrors = Partial<Record<'url' | 'objective' | 'max_steps' | 'max_duration_seconds', string>>

const MAX_OBJECTIVE_LENGTH = 500
const MIN_OBJECTIVE_LENGTH = 10

type NewSessionDialogProps = {
  open: boolean
  onOpenChange: (open: boolean) => void
  onCreated: (session: Session) => void
}

/** Mirrors the server's `SessionLimits` bounds; the server remains the authority. */
function validate(
  url: string,
  objective: string,
  maxSteps: string,
  maxDuration: string,
): { errors: FieldErrors; payload?: SessionCreatePayload } {
  const errors: FieldErrors = {}

  const trimmedUrl = url.trim()
  try {
    const parsed = new URL(trimmedUrl)
    if (parsed.protocol !== 'http:' && parsed.protocol !== 'https:') {
      errors.url = 'Only http and https URLs can be tested.'
    }
  } catch {
    errors.url = 'Enter a full URL, for example https://example.com.'
  }

  const trimmedObjective = objective.trim()
  if (trimmedObjective.length < MIN_OBJECTIVE_LENGTH) {
    errors.objective = `Describe the goal in at least ${MIN_OBJECTIVE_LENGTH} characters.`
  } else if (trimmedObjective.length > MAX_OBJECTIVE_LENGTH) {
    errors.objective = `Keep the objective under ${MAX_OBJECTIVE_LENGTH} characters.`
  }

  const steps = Number(maxSteps)
  if (!Number.isInteger(steps) || steps < 1 || steps > 50) {
    errors.max_steps = 'Between 1 and 50 steps.'
  }

  const duration = Number(maxDuration)
  if (!Number.isInteger(duration) || duration < 10 || duration > 1800) {
    errors.max_duration_seconds = 'Between 10 and 1800 seconds.'
  }

  if (Object.keys(errors).length > 0) return { errors }

  return {
    errors,
    payload: {
      url: trimmedUrl,
      objective: trimmedObjective,
      limits: { max_steps: steps, max_duration_seconds: duration },
    },
  }
}

/**
 * Radix unmounts dialog content when it closes, so this form is created fresh on
 * every open — no effect has to reset its fields.
 */
function NewSessionForm({
  onCreated,
  onCancel,
}: {
  onCreated: (session: Session) => void
  onCancel: () => void
}) {
  const [url, setUrl] = useState('')
  const [objective, setObjective] = useState('')
  const [maxSteps, setMaxSteps] = useState('20')
  const [maxDuration, setMaxDuration] = useState('300')
  const [errors, setErrors] = useState<FieldErrors>({})
  const [formError, setFormError] = useState<string | null>(null)
  const [isSubmitting, setIsSubmitting] = useState(false)

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setFormError(null)

    const result = validate(url, objective, maxSteps, maxDuration)
    setErrors(result.errors)
    if (!result.payload) return

    setIsSubmitting(true)
    try {
      onCreated(await createSession(result.payload))
    } catch (error) {
      if (error instanceof ApiError && error.status === 400) {
        setFormError(`Refused: ${error.message}`)
      } else {
        setFormError(error instanceof Error ? error.message : 'The request failed.')
      }
      setIsSubmitting(false)
    }
  }

  return (
    <>
      <DialogHeader>
        <DialogTitle>New testing session</DialogTitle>
        <DialogDescription>
          The target is validated server-side before anything is contacted.
        </DialogDescription>
      </DialogHeader>

      <form onSubmit={handleSubmit} className="mt-4 flex flex-col gap-4" noValidate>
        <div className="flex flex-col gap-1.5">
          <Label htmlFor="session-url">Target URL</Label>
          <Input
            id="session-url"
            name="url"
            type="url"
            inputMode="url"
            placeholder="https://example.com"
            autoComplete="off"
            value={url}
            onChange={(event) => setUrl(event.target.value)}
            aria-invalid={Boolean(errors.url)}
            aria-describedby={errors.url ? 'session-url-error' : undefined}
          />
          {errors.url && (
            <p id="session-url-error" className="text-[11px] text-rose-300">
              {errors.url}
            </p>
          )}
        </div>

        <div className="flex flex-col gap-1.5">
          <div className="flex items-baseline justify-between">
            <Label htmlFor="session-objective">Objective</Label>
            <span className="text-[11px] text-muted-foreground tabular-nums">
              {objective.trim().length}/{MAX_OBJECTIVE_LENGTH}
            </span>
          </div>
          <Textarea
            id="session-objective"
            name="objective"
            rows={3}
            maxLength={MAX_OBJECTIVE_LENGTH}
            placeholder="A valid user can sign up and land on the dashboard."
            value={objective}
            onChange={(event) => setObjective(event.target.value)}
            aria-invalid={Boolean(errors.objective)}
            aria-describedby={errors.objective ? 'session-objective-error' : undefined}
          />
          {errors.objective && (
            <p id="session-objective-error" className="text-[11px] text-rose-300">
              {errors.objective}
            </p>
          )}
        </div>

        <div className="grid gap-4 sm:grid-cols-2">
          <div className="flex flex-col gap-1.5">
            <Label htmlFor="session-steps">Max steps</Label>
            <Input
              id="session-steps"
              name="max_steps"
              type="number"
              min={1}
              max={50}
              value={maxSteps}
              onChange={(event) => setMaxSteps(event.target.value)}
              aria-invalid={Boolean(errors.max_steps)}
            />
            {errors.max_steps && <p className="text-[11px] text-rose-300">{errors.max_steps}</p>}
          </div>
          <div className="flex flex-col gap-1.5">
            <Label htmlFor="session-duration">Max duration (seconds)</Label>
            <Input
              id="session-duration"
              name="max_duration_seconds"
              type="number"
              min={10}
              max={1800}
              step={10}
              value={maxDuration}
              onChange={(event) => setMaxDuration(event.target.value)}
              aria-invalid={Boolean(errors.max_duration_seconds)}
            />
            {errors.max_duration_seconds && (
              <p className="text-[11px] text-rose-300">{errors.max_duration_seconds}</p>
            )}
          </div>
        </div>

        <p className="flex items-start gap-2 rounded-lg border border-border bg-muted/50 px-3 py-2 text-[11px] text-muted-foreground">
          <ShieldCheck className="mt-0.5 size-3.5 shrink-0" />
          Only test sites you own or have written permission to test.
        </p>

        {formError && (
          <p
            role="alert"
            className="rounded-lg border border-rose-500/25 bg-rose-500/10 px-3 py-2 text-[12px] text-rose-300"
          >
            {formError}
          </p>
        )}

        <DialogFooter>
          <Button type="button" variant="ghost" onClick={onCancel} disabled={isSubmitting}>
            Cancel
          </Button>
          <Button type="submit" disabled={isSubmitting}>
            {isSubmitting ? <Loader2 className="animate-spin" /> : <Plus />}
            {isSubmitting ? 'Creating…' : 'Create session'}
          </Button>
        </DialogFooter>
      </form>
    </>
  )
}

export function NewSessionDialog({ open, onOpenChange, onCreated }: NewSessionDialogProps) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent>
        <NewSessionForm onCreated={onCreated} onCancel={() => onOpenChange(false)} />
      </DialogContent>
    </Dialog>
  )
}
