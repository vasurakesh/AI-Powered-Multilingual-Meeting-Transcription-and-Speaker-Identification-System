/**
 * Durable chunk queue in IndexedDB. Every recorded chunk is written here before
 * any upload is attempted and removed only after the server confirms it, so
 * audio survives network outages, server restarts and page reloads.
 */
export interface StoredChunk {
  meetingId: string
  take: number
  sequence: number
  startOffset: number
  endOffset: number
  mimeType: string
  recordedAt: string
  blob: Blob
}

const DB_NAME = 'meetscribe-recordings'
const STORE = 'chunks'
const VERSION = 1

let dbPromise: Promise<IDBDatabase> | null = null

function open(): Promise<IDBDatabase> {
  if (!dbPromise) {
    dbPromise = new Promise((resolve, reject) => {
      const req = indexedDB.open(DB_NAME, VERSION)
      req.onupgradeneeded = () => {
        const store = req.result.createObjectStore(STORE, { keyPath: ['meetingId', 'take', 'sequence'] })
        store.createIndex('meeting', 'meetingId')
      }
      req.onsuccess = () => resolve(req.result)
      req.onerror = () => {
        dbPromise = null
        reject(req.error)
      }
    })
  }
  return dbPromise
}

function run<T>(mode: IDBTransactionMode, fn: (store: IDBObjectStore) => IDBRequest<T>): Promise<T> {
  return open().then(
    (db) =>
      new Promise<T>((resolve, reject) => {
        const tx = db.transaction(STORE, mode)
        const req = fn(tx.objectStore(STORE))
        tx.oncomplete = () => resolve(req.result)
        tx.onerror = () => reject(tx.error)
        tx.onabort = () => reject(tx.error)
      }),
  )
}

function compare(a: StoredChunk, b: StoredChunk) {
  return a.take - b.take || a.sequence - b.sequence
}

export const chunkStore = {
  put: (chunk: StoredChunk) => run('readwrite', (s) => s.put(chunk)).then(() => undefined),
  remove: (chunk: Pick<StoredChunk, 'meetingId' | 'take' | 'sequence'>) =>
    run('readwrite', (s) => s.delete([chunk.meetingId, chunk.take, chunk.sequence])).then(() => undefined),
  /** Pending chunks for one meeting, oldest first. */
  list: (meetingId: string) =>
    run<StoredChunk[]>('readonly', (s) => s.index('meeting').getAll(meetingId)).then((rows) => rows.sort(compare)),
  count: (meetingId: string) => run<number>('readonly', (s) => s.index('meeting').count(meetingId)),
  /** Meetings that still have chunks waiting, e.g. after a crash. */
  meetings: () =>
    run<StoredChunk[]>('readonly', (s) => s.getAll()).then((rows) => [...new Set(rows.map((r) => r.meetingId))]),
}

/** Asks the browser not to evict our storage under disk pressure. */
export async function requestPersistentStorage(): Promise<boolean> {
  try {
    return (await navigator.storage?.persist?.()) ?? false
  } catch {
    return false
  }
}
