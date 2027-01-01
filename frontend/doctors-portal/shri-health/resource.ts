// SHRI_HEALTH data layer. The screens read their mock data synchronously (`patient(id)`,
// `maybeEncounter(id)`); these readers keep that shape over the API with React Suspense: `read()`
// returns the value once it has loaded, and until then throws the pending promise, which the
// route's <Suspense> (RouteBoundary) waits on. A failure goes to RouteBoundary's "This screen
// could not open" card. It is kept for a few seconds, so React's retry right after an error
// shows the card instead of loading again, and then forgotten, so "Try again" loads again.

import { useEffect, useState } from 'react'

type Entry = { status: 'pending'; promise: Promise<void> } | { status: 'done'; value: unknown } | { status: 'failed'; error: unknown; at: number }

const FAILURE_KEPT_MS = 3000

const cache = new Map<string, Entry>()

/** True inside `start`: a value already asked for is left alone, whatever became of it. */
let starting = false

export function read<T>(key: string, load: () => Promise<T>): T {
  const entry = cache.get(key)
  if (starting && entry) throw entry
  if (entry?.status === 'done') return entry.value as T
  if (entry?.status === 'failed' && Date.now() - entry.at < FAILURE_KEPT_MS) throw entry.error
  if (entry?.status === 'pending') throw entry.promise
  const promise = load().then(
    (value) => void cache.set(key, { status: 'done', value }),
    (error: unknown) => void cache.set(key, { status: 'failed', error, at: Date.now() }),
  )
  cache.set(key, { status: 'pending', promise })
  throw promise
}

/** Start loading a value a screen will need, without waiting for it: the later `read` finds it on its way. */
export function warm(key: string, load: () => Promise<unknown>): void {
  if (cache.has(key)) return
  try {
    read(key, load)
  } catch {
    // Pending: `read` throws the promise it waits on. A failure stays in the cache for the reader to show.
  }
}

/** `warm` for functions built on `read`: starts what each one reads, and waits for none of them. */
export function start(...readers: (() => unknown)[]): void {
  starting = true
  try {
    for (const reader of readers) {
      try {
        reader()
      } catch {
        // Pending, or asked for before.
      }
    }
  } finally {
    starting = false
  }
}

/** What `reader` gives once it has loaded, for a detail the page must not wait for: undefined until
 *  then, and when it can't be read. */
export function useWhenRead<T>(reader: () => T): T | undefined {
  const [, again] = useState(0)
  let value: T | undefined
  let pending: Promise<unknown> | undefined
  try {
    value = reader()
  } catch (e) {
    if (e instanceof Promise) pending = e
  }
  useEffect(() => {
    if (!pending) return
    let live = true
    void pending.then(() => live && again((n) => n + 1))
    return () => {
      live = false
    }
  }, [pending])
  return value
}

/** Forget a loaded value (after a write changed it), so the next read loads it again. */
export function forget(key: string): void {
  cache.delete(key)
}

/** Load a value again while the screen keeps the one it has; if that fails, the next read loads it. */
export async function reload<T>(key: string, load: () => Promise<T>): Promise<void> {
  try {
    cache.set(key, { status: 'done', value: await load() })
  } catch {
    cache.delete(key)
  }
}

/** Forget every loaded value (after break-glass opened a chart the server refused before). */
export function forgetAll(): void {
  cache.clear()
}
