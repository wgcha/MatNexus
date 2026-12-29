/**
 * 5단계(재료 여럿) — **한 솔버, 한 파일.** 고급의 「BOM 혼합 덱」 과 같은 엔드포인트를 쓴다.
 *
 * 카드가 없는 재료를 조용히 빼지 않는다: 받기 전에 표가 말하고, 받은 뒤에는 몇 종이 무엇으로
 * 나갔는지 적는다.
 */

import { useState } from 'react'
import { Download, ShoppingBasket } from 'lucide-react'
import { Link } from 'react-router-dom'

import { easyApi, pickFormat, saveText, stateFor } from '@/modules/easy/api'
import type { Deck, MaterialPurposes, Purpose, SolverState } from '@/modules/easy/api'
import { UnitPicker, readMid, useUnits } from '@/modules/easy/CardStep'
import { requestHref } from '@/modules/easy/flow'
import type { Flow } from '@/modules/easy/flow'
import { SubstituteDialog } from '@/modules/easy/Substitutes'
import { BasketDialog, StateMark, plain } from '@/modules/easy/parts'
import { useRecent } from '@/modules/easy/store'
import { STATUS_LABELS } from '@/modules/fitting/api'
import { ErrorNotice } from '@/shared/components/ErrorNotice'
import { Button } from '@/shared/components/ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '@/shared/components/ui/card'
import { Input } from '@/shared/components/ui/input'
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from '@/shared/components/ui/table'

const FIRST_MID = 1001

export function DeckStep({
  flow,
  rows,
  purpose,
  go,
}: {
  flow: Flow
  rows: MaterialPurposes[]
  purpose: Purpose
  go: (change: Partial<Flow>) => void
}) {
  const units = useUnits()
  const { add } = useRecent()
  const [mids, setMids] = useState<Record<string, string>>({})
  const [literature, setLiterature] = useState(true)
  const [busy, setBusy] = useState(false)
  const [failed, setFailed] = useState<Error | null>(null)
  const [made, setMade] = useState<Deck | null>(null)
  const [saving, setSaving] = useState(false)
  const [swapping, setSwapping] = useState<string | null>(null)

  const lines = rows.map((row, index) => {
    const state = stateFor(row, purpose.key, flow.solver) as SolverState | undefined
    const format = pickFormat(state)
    const text = mids[row.material_id] ?? String(FIRST_MID + index)
    return {
      row,
      state,
      format,
      text,
      mid: readMid(text) ?? null,
      fromBook: !format && literature && row.catalog_material_id !== null,
    }
  })
  const swapped = lines.find((one) => one.row.material_id === swapping)
  const going = lines.filter((one) => one.format || one.fromBook)
  const without = lines.filter((one) => !one.format)
  const basic = lines.filter((one) => one.format?.level === 'basic')
  const used = going.map((one) => one.mid)
  const badMid = used.some((mid, index) => mid === null || used.indexOf(mid) !== index)
  const label = purpose.solvers.find((one) => one.key === flow.solver)?.label ?? flow.solver
  // 문헌 줄만 있어도 파일이 어느 솔버인지는 정해야 한다.
  const family = going.find((one) => one.format)?.format?.key ?? lines[0]?.state?.formats[0]?.key

  const build = async () => {
    if (!family || !units.system) return
    setBusy(true)
    setFailed(null)
    setMade(null)
    try {
      const deck = await easyApi.deck(
        going.map((one) => ({
          mid: one.mid!,
          name: one.row.material_name,
          material_id: one.format ? one.row.material_id : null,
          card_id: one.format?.card_id ?? null,
          format: one.format?.key ?? null,
          catalog_material_id: one.fromBook ? one.row.catalog_material_id : null,
          synthesize: false,
        })),
        family,
        units.system.key
      )
      setMade(deck)
      if (deck.card_count + deck.literature_count === 0) return
      saveText(deck.text, deck.filename)
      add({
        at: new Date().toISOString(),
        label: `${rows[0].material_name} 외 ${rows.length - 1}종`,
        purpose: purpose.key,
        solver: flow.solver,
        shown: `${purpose.label} · ${label}`,
        materials: rows.map((one) => one.material_id),
        chosen: flow.cards,
        cards: going.flatMap((one) =>
          one.format?.card_id
            ? [
                {
                  material_id: one.row.material_id,
                  format: one.format.key,
                  card_id: one.format.card_id,
                },
              ]
            : []
        ),
      })
    } catch (caught) {
      setFailed(caught instanceof Error ? caught : new Error('파일을 만들지 못했습니다.'))
    } finally {
      setBusy(false)
    }
  }

  return (
    <>
      <h2 className="mb-3 text-lg font-semibold">
        {purpose.label} · {label} — 재료 {rows.length}종 한 파일로
      </h2>
      <div className="grid items-start grid-cols-1 gap-4 lg:grid-cols-[minmax(0,1fr)_22rem]">
        <Card>
          <CardContent>
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead className="w-28">MID</TableHead>
                  <TableHead>재료</TableHead>
                  <TableHead>나갈 물성모델</TableHead>
                  <TableHead>출처</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {lines.map((one) => (
                  <TableRow key={one.row.material_id}>
                    <TableCell>
                      <Input
                        aria-label={`${one.row.material_name} MID`}
                        inputMode="numeric"
                        className="w-24"
                        value={one.text}
                        aria-invalid={
                          one.mid === null || used.filter((mid) => mid === one.mid).length > 1
                        }
                        onChange={(event) =>
                          setMids((now) => ({ ...now, [one.row.material_id]: event.target.value }))
                        }
                      />
                    </TableCell>
                    <TableCell className="font-medium">{one.row.material_name}</TableCell>
                    <TableCell>
                      <StateMark
                        state={!one.format ? 'none' : one.format.level === 'basic' ? 'basic' : 'ready'}
                      />{' '}
                      {one.format?.label ?? (one.fromBook ? '문헌 탄성 물성' : '카드 없음 — 빠짐')}
                      {!one.format && (
                        <Button
                          variant="outline"
                          size="sm"
                          className="ml-2"
                          aria-label={`${one.row.material_name} 대체 재료 찾기`}
                          onClick={() => setSwapping(one.row.material_id)}
                        >
                          대체 재료 찾기
                        </Button>
                      )}
                    </TableCell>
                    <TableCell>
                      {one.format
                        ? `${one.row.chosen ? `${one.row.chosen.label} · ` : ''}${one.format.card_code} · ${STATUS_LABELS[one.format.card_status ?? ''] ?? ''}`
                        : one.fromBook
                          ? `문헌 · ${one.row.catalog_material_name}`
                          : '—'}
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </CardContent>
        </Card>

        <div className="space-y-4">
          <Card>
            <CardHeader>
              <CardTitle>받기</CardTitle>
            </CardHeader>
            <CardContent className="space-y-3">
              <UnitPicker units={units} />
              <label className="flex items-start gap-2">
                <input
                  type="checkbox"
                  className="accent-primary mt-0.5 size-4"
                  checked={literature}
                  onChange={(event) => setLiterature(event.target.checked)}
                />
                <span>카드가 없으면 이어 둔 문헌 값(탄성)으로 채우기</span>
              </label>
              {badMid && <p className="text-destructive">MID 는 겹치지 않는 1 이상의 정수여야 합니다.</p>}
              <ErrorNotice error={failed ?? units.error} />
              <Button
                className="w-full"
                disabled={busy || going.length === 0 || badMid || !units.system}
                onClick={() => void build()}
              >
                <Download />
                {busy ? '만드는 중…' : `${going.length}종 한 파일로 받기`}
              </Button>
              <Button variant="outline" className="w-full" onClick={() => setSaving(true)}>
                <ShoppingBasket />
                바구니에 담기
              </Button>
              {made && (
                <div className="max-h-96 space-y-2 overflow-y-auto border-t pt-3" role="status">
                  <p className="font-medium">
                    {made.card_count + made.literature_count === 0
                      ? '파일에 들어간 재료가 없습니다'
                      : `받았습니다 — 사내 카드 ${made.card_count}종 · 문헌 ${made.literature_count}종`}
                  </p>
                  {made.skipped.map((one) => (
                    <p key={one.mid}>
                      빠짐: {one.name} — {plain(one.why)}
                    </p>
                  ))}
                  {made.fallbacks.map((one) => (
                    <p key={one.mid}>
                      탄성만: {one.name} — {plain(one.why)}
                    </p>
                  ))}
                  {[...new Set(made.notes.map(plain))].map((one) => (
                    <p key={one}>{one}</p>
                  ))}
                </div>
              )}
            </CardContent>
          </Card>

          {(without.length > 0 || basic.length > 0) && (
            <Card>
              <CardHeader>
                <CardTitle>모자란 재료</CardTitle>
              </CardHeader>
              <CardContent className="space-y-3">
                {basic.length > 0 && (
                  <p>
                    기본 카드 {basic.length}종{purpose.basic_note && ` — ${purpose.basic_note}`}
                  </p>
                )}
                {without.length > 0 && (
                  <p>
                    카드 없음 {without.length}종 —{' '}
                    {without
                      .slice(0, 5)
                      .map((one) => one.row.material_name)
                      .join(', ')}
                    {without.length > 5 && ` 외 ${without.length - 5}종`}
                  </p>
                )}
                <Button variant="outline" className="w-full" asChild>
                  <Link
                    to={requestHref({
                      materials: [...without, ...basic].map((one) => one.row.material_id),
                      purpose: purpose.key,
                      solver: flow.solver,
                    })}
                  >
                    {without.length + basic.length}종 한 번에 요청
                  </Link>
                </Button>
              </CardContent>
            </Card>
          )}
        </div>
      </div>
      {swapped && (
        <SubstituteDialog
          materialId={swapped.row.material_id}
          materialName={swapped.row.material_name}
          purpose={purpose}
          solver={flow.solver}
          action="이 재료로 바꾸기"
          taken={flow.materials}
          onPick={(id) => {
            const old = swapped.row.material_id
            // 해석 모델이 쓰는 번호는 그대로 둔다.
            setMids((now) => ({ ...now, [id]: swapped.text }))
            setMade(null)
            setSwapping(null)
            go({ materials: flow.materials.map((one) => (one === old ? id : one)) })
          }}
          onClose={() => setSwapping(null)}
        />
      )}
      {saving && <BasketDialog materials={flow.materials} onClose={() => setSaving(false)} />}
    </>
  )
}
