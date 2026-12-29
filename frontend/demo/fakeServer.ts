/**
 * 데모판의 서버 — **브라우저 안에서만 돈다.** `/api` 로 가는 요청을 가로채 녹화해 둔 응답
 * (`recorded.json.gz`)으로 답한다. 네트워크로 나가는 것이 없으므로 운영 서버 · DB 와 이어질
 * 길이 없다.
 *
 * 녹화에 없는 계산은 세 가지만 직접 한다: 재료 목록 거르기, 덱의 재료 번호(MID) 바꾸기 ·
 * 이어 붙이기, 측정 의뢰를 메모리에 적기. 나머지 쓰기는 거절하고 그렇다고 말한다.
 */

import type { components } from '@/shared/api/schema'

type Schemas = components['schemas']
type Material = Schemas['MaterialOut']
type Deck = Schemas['BomDeckOut']
type Commission = Schemas['CommissionDetailOut']
interface Refused {
  refused: { status: number; body: unknown }
}

export interface Recorded {
  mid: number
  session: { expires_in: number; user: Schemas['UserOut']; notice: unknown }
  materials: Material[]
  readiness: Schemas['MaterialPurposesOut'][]
  layouts: Record<string, unknown>
  exports: Record<string, string | Refused>
  decks: Record<string, Deck | Refused>
  get: Record<string, unknown>
  /** 시험 묶음을 통째로 골라 만든 카드와, 그 카드로 본 준비 상태. */
  testCards: {
    pick: Schemas['TestDataCardIn']
    card: Schemas['PropertyCardOut']
    row: Schemas['MaterialPurposesOut']
  }[]
}

const json = (body: unknown, status = 200) =>
  new Response(status === 204 ? null : JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  })

const refuse = (
  status: number,
  message: string,
  { code = 'MNX-DEMO-0001', details = {} }: { code?: string; details?: Record<string, unknown> } = {}
) => json({ error: { code, message, request_id: 'demo', details } }, status)

const isRefused = (value: unknown): value is Refused =>
  typeof value === 'object' && value !== null && 'refused' in value

/**
 * 녹화한 번호를 사용자의 번호로. 고정 폭 형식이라 **칸 폭을 지킨다** — 오른쪽 맞춤이면 앞
 * 공백을, 왼쪽 맞춤(Nastran 계열)이면 뒤 공백을 줄이거나 늘린다. 곡선 번호(MID 뒤에 0 이나
 * 01, 02 …가 붙은 것)도 함께 바뀐다.
 */
export function withMid(text: string, from: number, to: number, leftAligned: boolean): string {
  const grow = `${to}`.length - `${from}`.length
  const number = `(?<![\\d.])${from}(\\d{0,2})(?![\\d.])`
  // 한 줄에 번호가 잇달아 선다 — 줄이는 쪽 공백만 잡아야 옆 번호의 칸을 건드리지 않는다.
  if (leftAligned)
    return text.replace(
      new RegExp(`${number}( *)`, 'g'),
      (_, tail: string, after: string) =>
        `${to}${tail}` + (after.length > 1 ? ' '.repeat(Math.max(1, after.length - grow)) : after)
    )
  return text.replace(
    new RegExp(`( *)${number}`, 'g'),
    (_, before: string, tail: string) =>
      (before.length > 1 ? ' '.repeat(Math.max(0, before.length - grow)) : before) + `${to}${tail}`
  )
}

const isLeftAligned = (family: string) => family === 'nastran' || family === 'optistruct'

/** 재료별 덱을 한 파일로 — 서버의 `litdeck.combine_family` 와 같은 규약이다. */
export function combine(texts: string[], family: string): string {
  const bodies = texts.map((one) => one.replace(/\n+$/, '').split('\n'))
  if (family === 'dyna') {
    const cut = bodies.map((lines) =>
      lines.filter(
        (line, at) =>
          !(at === 0 && line.trim() === '*KEYWORD') &&
          !(at === lines.length - 1 && line.trim() === '*END')
      )
    )
    return `*KEYWORD\n${cut.map((lines) => lines.join('\n')).join('\n$\n')}\n*END\n`
  }
  if (family === 'openradioss') {
    const lines = bodies.flatMap((body, index) => {
      const own = body.at(-1) === '/END' ? body.slice(0, -1) : body
      if (index === 0) return own
      const unit = own.findIndex((line) => line.startsWith('/UNIT/'))
      return own.filter(
        (line, at) => line !== '#RADIOSS STARTER' && !(unit >= 0 && at >= unit && at < unit + 4)
      )
    })
    return `${[...lines, '/END'].join('\n')}\n`
  }
  return `${bodies.map((lines) => lines.join('\n')).join('\n')}\n`
}

/**
 * 「채택 전」 시험을 만든다(ADR 0105) — 녹화한 시험은 모두 채택돼 있어 그 흐름을 볼 수 없다.
 * 굽힘은 소성이 필요한 목적이면 요청으로, 진동이면 기본 처리로 카드가 된다. TD 인장은 담당자가 볼 것(녹화된
 * 경고)이 나와 요청으로 넘어간다.
 */
const passes = (kind: string) => kind === 'flexural'
const stops = (kind: string, orientation: string) => kind === 'tensile' && orientation === 'TD'

const PLASTIC = ['static', 'drop', 'forming']

function markDrafts(data: Recorded) {
  for (const [path, body] of Object.entries(data.get)) {
    if (!path.startsWith('/fitting/test-data?')) continue
    for (const source of (body as Schemas['TestDataOut']).sources) {
      source.linear_only = source.key === 'flexural'
      for (const branch of source.branches)
        for (const run of branch.bundles.flatMap((one) => one.runs))
          run.adopted = !passes(source.key) && !stops(source.key, branch.orientation)
      if (source.linear_only && PLASTIC.some((one) => path.endsWith(`purpose=${one}`))) {
        source.reason = '채택한 결과가 없고, 기본 처리로는 탄성계수만 나옵니다. 이 목적에는 소성이 필요합니다.'
        source.branches = []
        source.start = 0
      }
    }
  }
  for (const { pick, card, row } of data.testCards) {
    if (!passes(pick.test_type_key)) continue
    const count = pick.test_run_ids.length
    const label = card.label.replace(/(\d+건)$/, `$1(채택 전 ${count}건)`)
    const names = card.source.record_names
    const saved = data.get[`/fitting/cards/${card.id}`] as typeof card | undefined
    for (const one of [card, saved ?? card]) {
      one.label = label
      one.source = { ...one.source, unadopted: names }
    }
    if (row.chosen) row.chosen.label = label
  }
}

export function createServer(data: Recorded) {
  markDrafts(data)
  const commissions = Object.entries(data.get)
    .filter(([path]) => /^\/commissions\/[0-9a-f-]{36}$/.test(path))
    .map(([, body]) => structuredClone(body) as Commission)
    .sort((a, b) => b.seq - a.seq)
  // 상태마다 갈 수 있는 곳은 녹화한 의뢰에서 배운다 — 규칙을 여기 다시 적지 않는다.
  const byStatus = new Map(commissions.map((one) => [one.status, structuredClone(one)]))
  const labels = new Map(
    (data.get['/commissions/statuses'] as Schemas['CommissionStatusOut'][]).map((one) => [
      one.key,
      one.label,
    ])
  )
  const materials = new Map(data.materials.map((one) => [one.id, one]))
  const readiness = new Map(data.readiness.map((one) => [one.material_id, one]))
  const defaultUnits = (data.get['/fitting/unit-systems'] as Schemas['UnitSystemOut'][]).find(
    (one) => one.is_default
  )?.key

  function listMaterials(query: URLSearchParams) {
    const has = (texts: (string | null | undefined)[], wanted: string | null) =>
      !wanted || texts.some((one) => one?.toLowerCase().includes(wanted.toLowerCase()))
    const found = data.materials.filter((one) => {
      const uses = [...(one.applied_products ?? []), ...(one.applied_parts ?? [])]
      return (
        has([one.record_name, one.grade, one.alias, one.code, one.family, one.category, ...uses], query.get('q')) &&
        has(uses, query.get('use')) &&
        (!query.get('family') || one.family === query.get('family')) &&
        (!query.get('category') || one.category === query.get('category'))
      )
    })
    const offset = Number(query.get('offset') ?? 0)
    const limit = Number(query.get('limit') ?? 50)
    return { items: found.slice(offset, offset + limit), total: found.length, limit, offset }
  }

  /** 시험을 녹화하지 않은 재료 — 지금 나갈 카드만 말한다. */
  function noTests(query: URLSearchParams): Schemas['TestDataOut'] {
    const state = readiness
      .get(query.get('material_id') ?? '')
      ?.purposes.find((one) => one.key === query.get('purpose'))
    const used = state?.solvers
      .flatMap((one) => one.formats)
      .filter((one) => one.card_id)
      .sort((a, b) => Number(b.level === 'full') - Number(a.level === 'full'))[0]
    return {
      recommended: 'card',
      default: null,
      current: used?.card_code
        ? { code: used.card_code, label: used.label, status: used.card_status ?? 'draft' }
        : null,
      newer: null,
      sources: [],
    }
  }

  function buildDeck(body: Schemas['BomDeckIn']): Response {
    const units = body.units ?? defaultUnits
    const parts: { mid: number; name: string; deck: Deck }[] = []
    const skipped: Deck['skipped'] = []
    for (const row of body.rows ?? []) {
      const card = row.card_id ?? row.catalog_material_id
      const key = `${card}|${row.format ?? body.format}|${units}`
      // 문헌 줄은 같은 솔버의 어느 형식이든 탄성으로 나간다 — 녹화한 것 가운데 하나를 쓴다.
      const found = data.decks[key]
      if (!found || isRefused(found)) {
        const why = isRefused(found)
          ? ((found.refused.body as { error?: { message?: string } }).error?.message ?? '')
          : '데모판에 담지 않은 조합입니다.'
        skipped.push({ mid: row.mid, name: row.name ?? '', why })
        continue
      }
      parts.push({ mid: row.mid, name: row.name ?? '', deck: found })
    }
    if (parts.length === 0)
      return refuse(422, `덱에 실을 수 있는 부품이 없습니다 — ${skipped[0]?.why ?? ''}`)
    const family = parts[0].deck.format_family
    const sum = (pick: (deck: Deck) => number) =>
      parts.reduce((total, one) => total + pick(one.deck), 0)
    return json({
      ...parts[0].deck,
      text: combine(
        parts.map((one) => withMid(one.deck.text, data.mid, one.mid, isLeftAligned(family))),
        family
      ),
      skipped,
      notes: parts.flatMap((one) => one.deck.notes),
      card_count: sum((deck) => deck.card_count),
      literature_count: sum((deck) => deck.literature_count),
      rows: parts.flatMap((one) => one.deck.rows.map((row) => ({ ...row, mid: one.mid }))),
      fallbacks: parts.flatMap((one) => one.deck.fallbacks.map((row) => ({ ...row, mid: one.mid }))),
    } satisfies Deck)
  }

  /** 상태를 옮긴 뒤 할 수 있는 일. 녹화에 없는 상태(완료 · 결과 전달)에서는 더 못 옮긴다. */
  function permit(item: Commission, status: string) {
    const like = byStatus.get(status)
    item.status = status
    item.status_label = labels.get(status) ?? status
    item.status_at = new Date().toISOString()
    item.allowed = like?.allowed ?? []
    item.allowed_labels = like?.allowed_labels ?? {}
    item.note_required = like?.note_required ?? []
    item.can_edit = false
    item.can_link = false
    item.can_assign = false
    item.can_resolve = false
  }

  function createCommission(body: Schemas['CommissionCreateRequest']): Commission {
    const like = byStatus.get('submitted') ?? commissions[0]
    const now = new Date().toISOString()
    const lab = (data.get['/workspaces/options'] as { slug: string; name: string }[]).find(
      (one) => one.slug === body.lab_workspace_slug
    )
    const made: Commission = {
      ...structuredClone(like),
      id: crypto.randomUUID?.() ?? `demo-${Date.now()}`,
      seq: Math.max(0, ...commissions.map((one) => one.seq)) + 1,
      title: body.title,
      purpose: body.purpose,
      sample: null,
      material_hint: body.material_hint ?? null,
      sample_plan: body.sample_plan ?? null,
      due_on: body.due_on ?? null,
      priority: body.priority ?? 'normal',
      priority_label: body.priority === 'urgent' ? '급함' : '보통',
      created_at: now,
      item_count: body.items.length,
      event_count: 0,
      progress: {
        total: body.items.reduce((total, one) => total + (one.count ?? 1), 0),
        linked: 0,
        done: 0,
      },
      items: body.items.map((one, position) => ({
        ...structuredClone(like.items[0]),
        id: `demo-item-${position}`,
        position,
        test_type_key: null,
        test_type_label: null,
        property_hint: one.property_hint ?? one.test_type_key ?? null,
        count: one.count ?? 1,
        note: one.note ?? null,
      })),
      events: [{ ...structuredClone(like.events[0]), id: 'demo-event-0', at: now }],
    }
    if (lab) made.lab_workspace = { slug: lab.slug, name: lab.name }
    made.to_stewards = Boolean(body.to_stewards)
    if (made.to_stewards) made.lab_workspace = { slug: '_data-stewards', name: '자료 관리자' }
    permit(made, 'submitted')
    commissions.unshift(made)
    return made
  }

  function moveCommission(item: Commission, body: Schemas['CommissionEventRequest']): Commission {
    const from = item.status
    if (body.status) permit(item, body.status)
    item.event_count += 1
    item.events.push({
      id: `demo-event-${item.events.length}`,
      at: new Date().toISOString(),
      by: data.session.user.display_name,
      from_status: body.status ? from : null,
      to_status: body.status ?? null,
      to_status_label: body.status ? (labels.get(body.status) ?? null) : null,
      note: body.note ?? null,
    } as Commission['events'][number])
    return item
  }

  function listCommissions(query: URLSearchParams) {
    const q = query.get('q')?.toLowerCase()
    const found = commissions.filter(
      (one) =>
        (!query.get('status') || one.status === query.get('status')) &&
        (!q || one.title.toLowerCase().includes(q))
    )
    const offset = Number(query.get('offset') ?? 0)
    const limit = Number(query.get('limit') ?? 50)
    return { items: found.slice(offset, offset + limit), total: found.length, limit, offset }
  }

  return function answer(method: string, target: string, body: unknown): Response {
    const [path, search = ''] = target.split('?')
    const query = new URLSearchParams(search)
    if (path === '/auth/refresh' || path === '/auth/login')
      return json({ access_token: 'demo', ...data.session })
    if (path === '/auth/logout')
      return refuse(403, '데모판은 로그인 없이 열리므로 로그아웃이 없습니다.')

    if (path === '/materials' && method === 'GET') return json(listMaterials(query))
    if (path === '/materials/parts/tree') {
      // 녹화한 뒤에 트리의 재료에 분류 칸이 생겼다 — 다시 녹화하면 이 채움은 빼도 된다.
      const tree = structuredClone(data.get[path]) as Schemas['PartTreeOut']
      for (const one of tree.products.flatMap((product) => product.parts.flatMap((part) => part.materials))) {
        one.family ??= materials.get(one.id)?.family ?? ''
        one.category ??= materials.get(one.id)?.category ?? ''
      }
      return json(tree)
    }
    if (path === '/fitting/purpose-readiness') {
      const { material_ids: ids, card_ids: cards = [] } = body as Schemas['PurposeReadinessRequest']
      const chosen = new Map(
        data.testCards.filter((one) => cards.includes(one.card.id)).map((one) => [one.row.material_id, one.row])
      )
      return json(ids.flatMap((id) => chosen.get(id) ?? readiness.get(id) ?? []))
    }
    if (path === '/fitting/test-data' && !data.get[target]) return json(noTests(query))
    if (path === '/fitting/test-data/card') {
      const pick = body as Schemas['TestDataCardIn']
      const key = (one: Schemas['TestDataCardIn']) =>
        [one.material_id, one.stat, ...one.test_run_ids.toSorted()].join()
      const made = data.testCards.find((one) => key(one.pick) === key(pick))
      if (made && stops(pick.test_type_key, pick.orientation)) {
        const found = made.card.source.warnings as { record_name: string; label: string; message: string }[]
        const reasons = found.map((one) => `${one.record_name} — ${one.label}: ${one.message}`)
        return refuse(422, `기본 처리에서 담당자가 볼 것이 ${reasons.length}건 나와 카드를 만들지 않았습니다.`, {
          code: 'MNX-FITTING-0058',
          details: { reasons },
        })
      }
      return made
        ? json(made.card, 201)
        : refuse(422, '데모판에는 시험일 묶음을 통째로 고른 카드만 담겨 있습니다. 시험을 섞는 것은 설치판에서 됩니다.')
    }
    if (path === '/fitting/decks/bom') return buildDeck(body as Schemas['BomDeckIn'])

    const file = /^\/fitting\/cards\/([^/]+)\/export(\/layout)?$/.exec(path)
    if (file && method === 'GET') {
      const key = `${file[1]}|${query.get('format')}|${query.get('units') ?? defaultUnits}`
      const found = file[2] ? data.layouts[key] : data.exports[key]
      if (isRefused(found)) return json(found.refused.body, found.refused.status)
      if (typeof found === 'string') {
        const mid = Number(query.get('mid') ?? 1)
        const left = /^(nastran|optistruct)/.test(query.get('format') ?? '')
        return new Response(withMid(found, data.mid, mid, left))
      }
      if (found) return json(found)
    }

    if (path === '/commissions' && method === 'GET') return json(listCommissions(query))
    if (path === '/commissions' && method === 'POST')
      return json(createCommission(body as Schemas['CommissionCreateRequest']), 201)
    const asked = /^\/commissions\/([^/]+)(\/events)?$/.exec(path)
    const item = asked && commissions.find((one) => one.id === asked[1])
    if (item && method === 'GET') return json(item)
    if (item && asked[2]) return json(moveCommission(item, body as Schemas['CommissionEventRequest']))

    if (method === 'GET') {
      const found = data.get[target] ?? data.get[path] ?? materials.get(path.replace('/materials/', ''))
      if (found !== undefined) return json(found)
      console.warn('[demo] 녹화에 없음', target)
      return refuse(404, '데모판에 담지 않은 자료입니다.')
    }
    return refuse(403, '데모판에서는 저장 · 변경이 되지 않습니다(카드 요청만 연습할 수 있습니다).')
  }
}
