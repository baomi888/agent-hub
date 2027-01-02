// In-memory only. Never restore user-specific catalog state before auth resolves.
const snapshots = new Map<string, { owner: string; value: unknown; at: number }>();
const MAX_AGE = 5 * 60 * 1000;

export function readLibrarySnapshot<T>(key: string, owner?: string | null): T | null {
  if (!owner) return null;
  const entry = snapshots.get(key);
  if (!entry || entry.owner !== owner || Date.now() - entry.at > MAX_AGE) return null;
  return entry.value as T;
}

export function writeLibrarySnapshot<T>(key: string, owner: string, value: T): void {
  snapshots.set(key, { owner, value, at: Date.now() });
}

export function clearLibrarySnapshots(): void {
  snapshots.clear();
}
