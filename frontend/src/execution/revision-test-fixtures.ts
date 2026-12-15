import fixture from "../../../docs/fixtures/revision-http-examples.json"
import type { Result, ReviewCommand, ReviewOperation, ReviewSnapshot } from "../review/contract"

type ErrorBody = { detail: { code: string; message: string; currentVersion?: number } }
type Expected = {
  result: Result
  initial: ReviewSnapshot
  acceptPartial: ReviewOperation
  invalidDate: ErrorBody
  staleVersion: ErrorBody
  resync: ReviewSnapshot
  invalidateDependent: ReviewOperation
  repeatCorrection: ReviewOperation
  deletedOrForeign: ErrorBody
  expired: ErrorBody
}

export function revisionCase<K extends keyof Expected>(name: K) {
  const item = fixture.exchange.find(item => item.case === name)!
  return item as { case: K; path: string; method: string; status: number; request: ReviewCommand | null; response: Expected[K] }
}
