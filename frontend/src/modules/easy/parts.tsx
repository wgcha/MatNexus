/** 일반 모드 화면들이 함께 쓰는 조각 — 상태 표시 · 경로바 · 바구니 담기. */

import { useState } from 'react'
import { Check, ChevronRight, Link2 } from 'lucide-react'

import type { State } from '@/modules/easy/api'
import { STEPS, STEP_LABELS } from '@/modules/easy/flow'
import type { Flow, Step } from '@/modules/easy/flow'
import { useBaskets } from '@/modules/easy/store'
import { copyText } from '@/shared/lib/clipboard'
import { cn } from '@/shared/lib/utils'
import { Badge } from '@/shared/components/ui/badge'
import { Button } from '@/shared/components/ui/button'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/shared/components/ui/dialog'
import { Input } from '@/shared/components/ui/input'
import { Label } from '@/shared/components/ui/label'

/** 색과 함께 **모양도 다르다** — 색만으로 가르면 못 보는 사람이 있다. */
export const STATES: Record<State, { label: string; dot: string; badge: string }> = {
  ready: {
    label: '카드 있음',
    dot: 'text-emerald-600 dark:text-emerald-400',
    badge:
      'border-emerald-300 bg-emerald-50 text-emerald-800 dark:border-emerald-800 dark:bg-emerald-950 dark:text-emerald-200',
  },
  basic: {
    label: '기본 카드만',
    dot: 'text-amber-600 dark:text-amber-400',
    badge:
      'border-amber-300 bg-amber-50 text-amber-800 dark:border-amber-800 dark:bg-amber-950 dark:text-amber-200',
  },
  data: {
    label: '시험 데이터만',
    dot: 'text-amber-600 dark:text-amber-400',
    badge:
      'border-amber-300 bg-amber-50 text-amber-800 dark:border-amber-800 dark:bg-amber-950 dark:text-amber-200',
  },
  none: {
    label: '없음',
    dot: 'text-muted-foreground',
    badge: 'border-border bg-muted text-muted-foreground',
  },
}

/** 채운 만큼이 준비된 만큼. 글자 기호(◐ ◔)는 글꼴에 따라 깨져서 그린다. */
const FILL: Record<State, string> = {
  ready: 'M8 2a6 6 0 0 1 0 12A6 6 0 0 1 8 2Z',
  basic: 'M8 2a6 6 0 0 0 0 12Z',
  data: 'M8 8V2a6 6 0 0 1 6 6Z',
  none: '',
}

function StateIcon({ state }: { state: State }) {
  return (
    <svg viewBox="0 0 16 16" aria-hidden className={cn('inline size-3.5 align-[-2px]', STATES[state].dot)}>
      <circle cx="8" cy="8" r="6" fill="none" stroke="currentColor" strokeWidth="1.5" />
      <path d={FILL[state]} fill="currentColor" />
    </svg>
  )
}

/** 표시가 무슨 뜻인지 — 표 아래 한 줄. */
export function StateLegend() {
  return (
    <p className="text-muted-foreground mt-3 flex flex-wrap gap-x-4 text-xs">
      {(Object.keys(STATES) as State[]).map((state) => (
        <span key={state}>
          <StateIcon state={state} /> {STATES[state].label}
        </span>
      ))}
    </p>
  )
}

export function StateMark({ state, title }: { state: State; title?: string }) {
  const said = title ? `${title}: ${STATES[state].label}` : STATES[state].label
  return (
    <span role="img" aria-label={said} title={said} >
      <StateIcon state={state} />
    </span>
  )
}

export function StateBadge({ state }: { state: State }) {
  return (
    <Badge variant="outline" className={STATES[state].badge}>
      <StateIcon state={state} /> {STATES[state].label}
    </Badge>
  )
}

export function Segmented<T extends string>({
  label,
  value,
  options,
  onChange,
}: {
  label: string
  value: T
  options: { key: T; label: string }[]
  onChange: (key: T) => void
}) {
  return (
    <div role="group" aria-label={label} className="bg-muted flex w-fit shrink-0 gap-0.5 rounded-md p-0.5">
      {options.map((one) => (
        <button
          key={one.key}
          type="button"
          aria-pressed={one.key === value}
          onClick={() => onChange(one.key)}
          className={cn(
            'rounded px-2.5 py-1 text-xs font-medium',
            one.key === value
              ? 'bg-background text-foreground shadow-sm'
              : 'text-muted-foreground hover:text-foreground'
          )}
        >
          {one.label}
        </button>
      ))}
    </div>
  )
}

/** 지금 어디까지 골랐나. 지난 단계를 누르면 그 자리로 — 고른 것은 남는다. */
export function PathBar({
  flow,
  chosen,
  onStep,
}: {
  flow: Flow
  /** 단계마다 고른 것의 이름. */
  chosen: Partial<Record<Step, string>>
  onStep: (step: Step) => void
}) {
  const [copied, setCopied] = useState<boolean | null>(null)
  const at = STEPS.indexOf(flow.step)
  const filled: Record<Step, boolean> = {
    material: true,
    purpose: flow.materials.length > 0,
    data: flow.materials.length > 0 && flow.purpose !== '',
    solver: flow.materials.length > 0 && flow.purpose !== '',
    card: flow.materials.length > 0 && flow.purpose !== '' && flow.solver !== '',
  }
  return (
    <div className="mb-5 flex flex-wrap items-center gap-1 border-b pb-3">
      <ol className="flex flex-wrap items-center gap-1" aria-label="진행 단계">
        {STEPS.map((step, index) => (
          <li key={step} className="flex items-center gap-1">
            {index > 0 && <ChevronRight className="text-muted-foreground size-4" />}
            <button
              type="button"
              disabled={!filled[step]}
              aria-current={step === flow.step ? 'step' : undefined}
              onClick={() => onStep(step)}
              className={cn(
                'flex items-center gap-2 rounded-md px-2.5 py-1.5 text-sm',
                step === flow.step ? 'bg-muted font-medium' : 'text-muted-foreground',
                filled[step] ? 'hover:text-foreground' : 'opacity-60'
              )}
            >
              <span
                className={cn(
                  'flex size-5 items-center justify-center rounded-full border text-xs',
                  index < at && 'bg-primary text-primary-foreground border-primary'
                )}
              >
                {index < at ? <Check className="size-3" /> : index + 1}
              </span>
              {STEP_LABELS[step]}
              {index < at && chosen[step] && (
                <span className="text-foreground max-w-56 truncate font-medium">{chosen[step]}</span>
              )}
            </button>
          </li>
        ))}
      </ol>
      {flow.materials.length > 0 && (
        <Button
          variant="ghost"
          size="sm"
          className="ml-auto"
          onClick={async () => setCopied(await copyText(window.location.href))}
        >
          <Link2 />
          {copied === null ? '링크 복사' : copied ? '복사됨' : '복사 실패'}
        </Button>
      )}
    </div>
  )
}

export function BasketDialog({
  materials,
  onClose,
}: {
  materials: string[]
  onClose: () => void
}) {
  const { baskets, put } = useBaskets()
  const [name, setName] = useState('')
  const save = (to: string) => {
    put(to, materials)
    onClose()
  }
  return (
    <Dialog open onOpenChange={(open) => !open && onClose()}>
      <DialogContent className="sm:max-w-md">
        <DialogHeader>
          <DialogTitle>바구니에 담기 — 재료 {materials.length}종</DialogTitle>
          <DialogDescription>
            다음에 같은 재료 묶음을 바로 불러옵니다. 이 브라우저에 저장됩니다.
          </DialogDescription>
        </DialogHeader>
        {baskets.length > 0 && (
          <div className="flex flex-wrap gap-2">
            {baskets.map((one) => (
              <Button key={one.id} variant="outline" size="sm" onClick={() => save(one.name)}>
                {one.name} · {one.materials.length}종에 추가
              </Button>
            ))}
          </div>
        )}
        <form
          id="easy-basket"
          onSubmit={(event) => {
            event.preventDefault()
            if (name.trim()) save(name.trim())
          }}
          className="space-y-2"
        >
          <Label htmlFor="easy-basket-name">새 바구니 이름</Label>
          <Input
            id="easy-basket-name"
            value={name}
            maxLength={60}
            placeholder="예: A Pro 낙하 후보"
            onChange={(event) => setName(event.target.value)}
          />
        </form>
        <DialogFooter>
          <Button type="submit" form="easy-basket" disabled={!name.trim()}>
            새로 담기
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}

/** 덱 주석은 강조를 `**` 로 적는다 — 파일에서는 뜻이 있지만 화면에서는 글자 그대로 보인다. */
export const plain = (text: string) => text.replaceAll('**', '')

/** 고르는 칸. 이 저장소의 다른 덱 화면과 같은 모양의 기본 `<select>` 다. */
export const SELECT_CLASS = 'border-input bg-background h-9 w-full rounded-md border px-2 text-sm'
