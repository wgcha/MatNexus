/** 역공학 실행의 상태와 진행 막대 — 시험 화면 · 목록 · 상세가 같은 모양으로 쓴다. */

import { STATUS_LABEL } from '@/modules/composite/api'
import type { InverseRun } from '@/modules/composite/api'
import { Badge } from '@/shared/components/ui/badge'

const TONE: Record<string, string> = {
  done: 'border-emerald-500/40 bg-emerald-500/10 text-emerald-700 dark:text-emerald-400',
  blocked: 'border-amber-500/40 bg-amber-500/10 text-amber-700 dark:text-amber-400',
  failed: 'border-destructive/40 bg-destructive/10 text-destructive',
}

export function InverseStatus({ run }: { run: InverseRun }) {
  const stopping = run.cancel_requested && run.status === 'running'
  return (
    <Badge variant="outline" className={TONE[run.status] ?? ''}>
      {stopping ? '취소하는 중' : (STATUS_LABEL[run.status] ?? run.status)}
    </Badge>
  )
}

export function InverseBar({ run }: { run: InverseRun }) {
  const share = run.jobs_total > 0 ? Math.min(1, run.jobs_done / run.jobs_total) : 0
  return (
    <div
      role="progressbar"
      aria-label="역공학 진행"
      aria-valuemin={0}
      aria-valuemax={run.jobs_total}
      aria-valuenow={run.jobs_done}
      className="bg-muted h-1.5 overflow-hidden rounded-full"
    >
      <div className="bg-primary h-full" style={{ width: `${share * 100}%` }} />
    </div>
  )
}
