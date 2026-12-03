/** 样本谱系 / 标本领用交接的前端接口封装。 */
import { request } from './client'

export type LineageRow = Record<string, any> & { id: number }

export interface SameNameSource {
  简称: string
  sample_ids: number[]
  sample_nos: string[]
  count: number
}

export interface LineageGroup extends LineageRow {
  specimens: LineageRow[]
  标本数?: number
  same_short_name?: boolean
  same_name_count?: number
  改号记录?: LineageRow[]
  箱号变更记录?: LineageRow[]
  台账记录?: LineageRow[]
  签收记录?: LineageRow[]
}

export interface LineageResult {
  ok: boolean
  groups: LineageGroup[]
  samples: LineageGroup[]
  specimens: LineageRow[]
  orphan_specimens: LineageRow[]
  same_name_sources: SameNameSource[]
  total_samples: number
  total_specimens: number
}

export interface HandoverListResult {
  ok: boolean
  items: LineageRow[]
  total: number
}

export interface LedgerResult {
  ok: boolean
  sample: LineageGroup
  events: LineageRow[]
  handovers: LineageRow[]
  receipts: LineageRow[]
  renumber_history: LineageRow[]
  box_history: LineageRow[]
  ledger: LineageRow[]
}

export interface TraceResult {
  ok: boolean
  specimen: LineageRow
  source_sample: LineageGroup | null
  events: LineageRow[]
  handovers: LineageRow[]
  renumber_history: LineageRow[]
  relocate_history: LineageRow[]
  current_destination: LineageRow
}

export interface ActionEnvelope {
  ok: boolean
  message: string
  [key: string]: any
}

function buildQuery(params: Record<string, string>): string {
  const query = new URLSearchParams()
  for (const [key, value] of Object.entries(params)) {
    if (value !== '' && value !== undefined && value !== null) query.set(key, value)
  }
  const text = query.toString()
  return text ? `?${text}` : ''
}

async function getJson<T>(path: string): Promise<T> {
  const response = await request(path)
  if (!response.ok) throw new Error(`接口返回 ${response.status}，数据未更新`)
  return (await response.json()) as T
}

async function postJson<T = ActionEnvelope>(path: string, body: unknown): Promise<T> {
  const response = await request(path, {
    method: 'POST',
    body: JSON.stringify(body ?? {}),
  })
  let data: any = null
  try {
    data = await response.json()
  } catch {
    throw new Error(`接口返回 ${response.status}，响应无法解析`)
  }
  if (!response.ok) {
    throw new Error(data?.message ?? `请求失败（${response.status}）`)
  }
  return data as T
}

export function fetchLineage(params: Record<string, string> = {}): Promise<LineageResult> {
  return getJson<LineageResult>(`/api/lineage${buildQuery(params)}`)
}

export function fetchHandovers(params: Record<string, string> = {}): Promise<HandoverListResult> {
  return getJson<HandoverListResult>(`/api/handovers${buildQuery({ size: '200', ...params })}`)
}

export function fetchSampleLedger(sampleId: number): Promise<LedgerResult> {
  return getJson<LedgerResult>(`/api/sample/${sampleId}/ledger`)
}

export function fetchSpecimenTrace(specimenId: number): Promise<TraceResult> {
  return getJson<TraceResult>(`/api/specimen/${specimenId}/trace`)
}

export function createLinkedSpecimens(body: unknown): Promise<ActionEnvelope & { specimens: LineageRow[] }> {
  return postJson(`/api/lineage/specimens`, body)
}

export function correctSampleSource(sampleId: number, body: Record<string, string>): Promise<ActionEnvelope> {
  return postJson(`/api/sample/${sampleId}/correct-source`, body)
}

export function correctSampleBox(sampleId: number, body: Record<string, string>): Promise<ActionEnvelope> {
  return postJson(`/api/sample/${sampleId}/correct-box`, body)
}

export function recordSampleReceipt(sampleId: number, body: Record<string, string>): Promise<ActionEnvelope> {
  return postJson(`/api/sample/${sampleId}/receipt`, body)
}

export function relocateSpecimen(specimenId: number, body: Record<string, string>): Promise<ActionEnvelope> {
  return postJson(`/api/specimen/${specimenId}/relocate`, body)
}

export function renumberSpecimen(specimenId: number, body: Record<string, string>): Promise<ActionEnvelope> {
  return postJson(`/api/specimen/${specimenId}/renumber`, body)
}

export function createHandover(body: Record<string, any>): Promise<ActionEnvelope & { handover?: LineageRow; deduped?: boolean }> {
  return postJson(`/api/handovers`, body)
}

export function acknowledgeHandover(handoverId: number, body: Record<string, string> = {}): Promise<ActionEnvelope> {
  return postJson(`/api/handovers/${handoverId}/callback`, body)
}
