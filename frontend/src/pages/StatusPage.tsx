import { useHealth } from '../api/health'

type State = 'ok' | 'down' | 'checking'

const LABEL: Record<State, string> = {
  ok: 'Connected',
  down: 'Not reachable',
  checking: 'Checking…',
}

const DOT: Record<State, string> = {
  ok: 'bg-emerald-500',
  down: 'bg-red-500',
  checking: 'bg-slate-300',
}

function StatusRow({ name, state }: { name: string; state: State }) {
  return (
    <li className="flex items-center justify-between py-3">
      <span className="font-medium">{name}</span>
      <span className="flex items-center gap-2 text-sm text-slate-600">
        <span className={`size-2.5 rounded-full ${DOT[state]}`} aria-hidden="true" />
        {LABEL[state]}
      </span>
    </li>
  )
}

/** Phase 0 placeholder: proves the browser, API and database are wired together. */
export function StatusPage() {
  const health = useHealth()

  let api: State = 'checking'
  let database: State = 'checking'
  if (health.isError) {
    api = 'down'
    database = 'down'
  } else if (health.data) {
    api = 'ok'
    database = health.data.database === 'ok' ? 'ok' : 'down'
  }

  return (
    <main className="mx-auto max-w-md px-4 py-16">
      <h1 className="text-2xl font-semibold">Meeting Room Booking</h1>
      <p className="mt-2 text-sm text-slate-600">
        Project setup is complete. Booking features arrive in the next phases.
      </p>
      <ul className="mt-8 divide-y divide-slate-200 rounded-lg border border-slate-200 bg-white px-4">
        <StatusRow name="API" state={api} />
        <StatusRow name="Database" state={database} />
      </ul>
    </main>
  )
}
