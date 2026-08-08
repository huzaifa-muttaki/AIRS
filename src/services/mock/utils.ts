import { env } from "@/config/env"
import { NotFoundError } from "@/services/api/errors"

/** Simulates network latency so loading states are real, not instant. */
export function mockDelay<T>(value: T, ms: number = env.mockLatencyMs): Promise<T> {
  return new Promise((resolve) => setTimeout(() => resolve(value), ms))
}

export function findOrThrow<T>(items: T[], predicate: (item: T) => boolean, resource: string, id: string): T {
  const found = items.find(predicate)
  if (!found) throw new NotFoundError(resource, id)
  return found
}
