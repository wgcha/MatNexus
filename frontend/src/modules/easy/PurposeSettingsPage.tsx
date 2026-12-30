/**
 * 사용목적 · 카드 분류(관리 모드, ADR 0108).
 *
 * 일반 모드의 「어떤 해석에 쓰나요?」 와, 카드 형식마다 어느 목적에 쓰는지를 여기서 정한다. 전에는
 * 서버의 파일이라 화면에서 등록한 형식(박스의 Xia 계수)은 일반 모드에 나올 길이 없었다.
 */

import { useState } from 'react'
import type { ReactNode } from 'react'
import { ArrowDown, ArrowUp, Pencil, Plus } from 'lucide-react'

import { Segmented } from '@/modules/easy/parts'
import { arrange, purposeSettingsApi } from '@/modules/easy/purposeSettings'
import type {
  FormatSetting,
  Level,
  PurposeFields,
  PurposeSetting,
  PurposeSettings,
} from '@/modules/easy/purposeSettings'
import { useAuth } from '@/shared/auth/AuthContext'
import { isDataSteward } from '@/shared/auth/roles'
import { ConfirmDialog } from '@/shared/components/ConfirmDialog'
import { ErrorNotice } from '@/shared/components/ErrorNotice'
import { PageHeader } from '@/shared/components/PageHeader'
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
import { Skeleton } from '@/shared/components/ui/skeleton'
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from '@/shared/components/ui/table'
import { useResource } from '@/shared/hooks/useResource'

const EMPTY: PurposeFields = {
  label: '',
  hint: '',
  models: '',
  basic_note: '',
  plastic: true,
  addon: false,
  hidden: false,
}

const LEVELS: { key: Level; label: string }[] = [
  { key: 'full', label: '맞는 카드' },
  { key: 'basic', label: '기본 카드' },
  { key: 'off', label: '안 씀' },
]

/** 솔버 칸의 「직접 입력」 — 솔버 이름과 겹치지 않는 값. */
const TYPED = '__typed__'

/** 저장하는 동안의 상태와 오류 — 창마다 같다. */
function useSaving() {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<Error | null>(null)
  const save = async (work: () => Promise<void>) => {
    setBusy(true)
    setError(null)
    try {
      await work()
    } catch (caught) {
      setError(caught instanceof Error ? caught : new Error('저장하지 못했습니다.'))
    } finally {
      setBusy(false)
    }
  }
  return { busy, error, save }
}

function Check({
  checked,
  onChange,
  title,
  children,
}: {
  checked: boolean
  onChange: (next: boolean) => void
  title: string
  children: ReactNode
}) {
  return (
    <label className="flex items-start gap-2">
      <input
        type="checkbox"
        className="mt-1"
        checked={checked}
        onChange={(event) => onChange(event.target.checked)}
      />
      <span>
        {title}
        <span className="text-muted-foreground block text-sm">{children}</span>
      </span>
    </label>
  )
}

function PurposeDialog({
  item,
  onDone,
  onClose,
}: {
  /** 없으면 새 목적. */
  item: PurposeSetting | null
  onDone: (now: PurposeSettings) => void
  onClose: () => void
}) {
  const [form, setForm] = useState<PurposeFields>(
    item
      ? {
          label: item.label,
          hint: item.hint,
          models: item.models,
          basic_note: item.basic_note,
          plastic: item.plastic,
          addon: item.addon,
          hidden: item.hidden,
        }
      : EMPTY
  )
  const [removing, setRemoving] = useState(false)
  const { busy, error, save } = useSaving()
  const text = (key: 'label' | 'hint' | 'models' | 'basic_note', label: string, example: string) => (
    <div className="space-y-1.5">
      <Label htmlFor={`purpose-${key}`}>{label}</Label>
      <Input
        id={`purpose-${key}`}
        value={form[key]}
        maxLength={key === 'label' ? 60 : 200}
        placeholder={example}
        onChange={(event) => setForm({ ...form, [key]: event.target.value })}
      />
    </div>
  )
  const reset = () =>
    save(async () => {
      onDone(await purposeSettingsApi.reset(item!.key))
    })
  if (item && removing)
    return (
      <ConfirmDialog
        open
        title={`「${item.label}」 목적 삭제`}
        body={
          error ? (
            <ErrorNotice error={error} />
          ) : (
            '일반 화면에서 사라지고, 이 목적에 넣은 카드 분류도 함께 지워집니다. 카드는 그대로입니다.'
          )
        }
        busy={busy}
        onConfirm={() => void reset()}
        onClose={() => setRemoving(false)}
      />
    )
  return (
    <Dialog open onOpenChange={(open) => !open && onClose()}>
      <DialogContent className="sm:max-w-lg">
        <DialogHeader>
          <DialogTitle>{item ? `「${item.label}」 고치기` : '사용목적 추가'}</DialogTitle>
          <DialogDescription>
            {item
              ? '저장하면 모든 사용자의 일반 화면에 바로 반영됩니다.'
              : '추가한 뒤 아래 「카드 분류」 에서 형식을 하나 이상 넣어야 일반 화면에 나옵니다.'}
          </DialogDescription>
        </DialogHeader>
        <form
          id="purpose-form"
          className="space-y-3"
          onSubmit={(event) => {
            event.preventDefault()
            void save(async () =>
              onDone(
                item
                  ? await purposeSettingsApi.change(item.key, form)
                  : await purposeSettingsApi.add(form)
              )
            )
          }}
        >
          {text('label', '이름', '예: 포장 적재')}
          {text('hint', '어떤 해석인가', '예: 쌓아 둔 박스의 눌림')}
          {text('models', '물성 모델', '예: 박스 Xia 계수')}
          {text('basic_note', '「기본 카드」 로 나갈 때 모자란 점', '예: 속도 의존 없음')}
          <Check
            title="소성이 있어야 하는 해석"
            checked={form.plastic ?? true}
            onChange={(plastic) => setForm({ ...form, plastic })}
          >
            켜면 탄성만 나오는 시험(굽힘)으로는 카드를 자동으로 만들지 않습니다.
          </Check>
          <Check
            title="구조 재료에 덧붙이는 카드"
            checked={form.addon ?? false}
            onChange={(addon) => setForm({ ...form, addon })}
          >
            피로 S-N 처럼 단독으로는 재료가 아닌 것. CAE 플러그인에는 보이지 않습니다.
          </Check>
          {item && (
            <Check
              title="일반 화면에서 숨기기"
              checked={form.hidden ?? false}
              onChange={(hidden) => setForm({ ...form, hidden })}
            >
              분류는 남습니다. 다시 켜면 그대로 돌아옵니다.
            </Check>
          )}
        </form>
        <ErrorNotice error={error} />
        <DialogFooter>
          {item && !item.builtin && (
            <Button variant="outline" className="mr-auto" disabled={busy} onClick={() => setRemoving(true)}>
              삭제
            </Button>
          )}
          {item?.builtin && item.changed && (
            <Button variant="outline" className="mr-auto" disabled={busy} onClick={() => void reset()}>
              처음 값으로
            </Button>
          )}
          <Button type="submit" form="purpose-form" disabled={busy || !form.label.trim()}>
            {busy ? '저장 중…' : '저장'}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}

function FormatDialog({
  item,
  settings,
  onDone,
  onClose,
}: {
  item: FormatSetting
  settings: PurposeSettings
  onDone: (now: PurposeSettings) => void
  onClose: () => void
}) {
  const [solver, setSolver] = useState(item.solver)
  const [levels, setLevels] = useState<Record<string, Level>>(item.levels)
  const { busy, error, save } = useSaving()
  const [typing, setTyping] = useState(false)
  return (
    <Dialog open onOpenChange={(open) => !open && onClose()}>
      <DialogContent className="sm:max-w-lg">
        <DialogHeader>
          <DialogTitle>{item.label}</DialogTitle>
          <DialogDescription>
            {item.requires.length > 0
              ? `이 값이 든 카드가 이 형식으로 나옵니다: ${item.requires.join(' · ')}`
              : '꼭 있어야 하는 값을 정해 두지 않은 형식입니다. 상관없는 카드도 「카드 있음」 으로 보일 수 있습니다.'}
          </DialogDescription>
        </DialogHeader>
        <form
          id="format-form"
          className="space-y-4"
          onSubmit={(event) => {
            event.preventDefault()
            void save(async () =>
              onDone(await purposeSettingsApi.classify(item.key, solver.trim(), levels))
            )
          }}
        >
          <div className="space-y-1.5">
            <Label htmlFor="format-solver">솔버</Label>
            {/* 자동 완성(datalist)은 적힌 글자로 목록을 걸러, 짐작한 솔버가 채워져 있으면 나머지가 안 보였다. */}
            <select
              id="format-solver"
              className="border-input bg-background h-9 w-full rounded-md border px-2 text-sm"
              value={typing ? TYPED : solver}
              onChange={(event) => {
                const picked = event.target.value
                setTyping(picked === TYPED)
                setSolver(picked === TYPED ? '' : picked)
              }}
            >
              <option value="" disabled>
                솔버 선택
              </option>
              {settings.solvers.map((one) => (
                <option key={one} value={one}>
                  {one}
                </option>
              ))}
              <option value={TYPED}>목록에 없음 — 직접 입력</option>
            </select>
            {typing && (
              <Input
                aria-label="새 솔버 이름"
                value={solver}
                maxLength={60}
                placeholder="예: Feko"
                onChange={(event) => setSolver(event.target.value)}
              />
            )}
            <p className="text-muted-foreground text-sm">
              「해석용 물성 정의」 에 있는 솔버가 나옵니다. 정의 이름의 괄호 앞을 솔버로 읽습니다. 예:
              「HFSS (유전)」
            </p>
          </div>
          <div className="space-y-2">
            {settings.purposes.map((one) => (
              <div key={one.key} className="flex items-center justify-between gap-3">
                <span>{one.label}</span>
                <Segmented
                  label={one.label}
                  value={levels[one.key] ?? 'off'}
                  options={LEVELS}
                  onChange={(level) => setLevels({ ...levels, [one.key]: level })}
                />
              </div>
            ))}
          </div>
          <p className="text-muted-foreground text-sm">
            「기본 카드」 는 파일은 나오지만 그 목적에는 모자란 카드입니다. 받는 사람에게 모자란 점을
            함께 알립니다.
          </p>
        </form>
        <ErrorNotice error={error} />
        <DialogFooter>
          {item.changed && (
            <Button
              variant="outline"
              className="mr-auto"
              disabled={busy}
              onClick={() =>
                void save(async () => onDone(await purposeSettingsApi.resetFormat(item.key)))
              }
            >
              {item.builtin ? '처음 분류로' : '분류 지우기'}
            </Button>
          )}
          <Button type="submit" form="format-form" disabled={busy || !solver.trim()}>
            {busy ? '저장 중…' : '저장'}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}

function FormatTable({
  items,
  settings,
  onEdit,
}: {
  items: FormatSetting[]
  settings: PurposeSettings
  onEdit: ((one: FormatSetting) => void) | null
}) {
  return (
    <Table>
      <TableHeader>
        <TableRow>
          <TableHead>솔버</TableHead>
          <TableHead>카드 형식</TableHead>
          {settings.purposes.map((one) => (
            <TableHead key={one.key}>{one.label}</TableHead>
          ))}
          {onEdit && <TableHead className="w-12" />}
        </TableRow>
      </TableHeader>
      <TableBody>
        {items.map((item) => (
          <TableRow key={item.key}>
            <TableCell>{item.solver || '—'}</TableCell>
            <TableCell>
              <span className="flex flex-wrap items-center gap-2">
                {item.label}
                {!item.builtin && <Badge variant="secondary">등록한 정의</Badge>}
                {item.builtin && item.changed && <Badge variant="outline">고침</Badge>}
              </span>
            </TableCell>
            {settings.purposes.map((one) => {
              const level = item.levels[one.key]
              return (
                <TableCell key={one.key}>
                  {level ? (
                    <Badge variant={level === 'full' ? 'default' : 'outline'}>
                      {level === 'full' ? '맞음' : '기본'}
                    </Badge>
                  ) : (
                    <span className="text-muted-foreground">—</span>
                  )}
                </TableCell>
              )
            })}
            {onEdit && (
              <TableCell>
                <Button
                  variant="ghost"
                  size="icon"
                  title="분류"
                  aria-label={`${item.label} 분류`}
                  onClick={() => onEdit(item)}
                >
                  <Pencil />
                </Button>
              </TableCell>
            )}
          </TableRow>
        ))}
      </TableBody>
    </Table>
  )
}

export default function PurposeSettingsPage() {
  const canEdit = isDataSteward(useAuth().user)
  const loaded = useResource(() => purposeSettingsApi.read(), [])
  // 고친 뒤에는 서버가 돌려준 것이 지금이다.
  const [saved, setSaved] = useState<PurposeSettings | null>(null)
  const [purpose, setPurpose] = useState<PurposeSetting | 'new' | null>(null)
  const [format, setFormat] = useState<FormatSetting | null>(null)
  const [unusedShown, setUnusedShown] = useState(false)
  const moving = useSaving()
  const settings = saved ?? loaded.data
  const done = (now: PurposeSettings) => {
    setSaved(now)
    setPurpose(null)
    setFormat(null)
  }

  const header = (
    <PageHeader
      title="사용목적 · 카드 분류"
      description="일반 모드의 「어떤 해석에 쓰나요?」 에 나오는 목적과, 카드 형식마다 어느 목적에 쓰는지를 정합니다."
    />
  )
  if (!settings)
    return (
      <div>
        {header}
        {loaded.error ? <ErrorNotice error={loaded.error} /> : <Skeleton className="h-64 w-full" />}
      </div>
    )

  const { waiting, used, unused } = arrange(settings.formats)
  const move = (at: number, by: number) => {
    const keys = settings.purposes.map((one) => one.key)
    ;[keys[at], keys[at + by]] = [keys[at + by], keys[at]]
    void moving.save(async () => setSaved(await purposeSettingsApi.order(keys)))
  }
  const edit = canEdit ? setFormat : null

  return (
    <div>
      {header}
      {!canEdit && <p className="mb-4 text-sm">고치는 것은 자료 관리자만 할 수 있습니다.</p>}

      {waiting.length > 0 && (
        <section
          aria-labelledby="waiting-heading"
          className="mb-8 rounded-lg border border-amber-300 p-4 dark:border-amber-800"
        >
          <h2 id="waiting-heading" className="font-semibold">
            분류를 기다리는 형식 {waiting.length}개
          </h2>
          <p className="text-muted-foreground mb-3 text-sm">
            등록했지만 어느 목적에도 넣지 않아, 이 형식의 카드는 일반 모드에 나오지 않습니다.
          </p>
          <ul className="space-y-2">
            {waiting.map((one) => (
              <li key={one.key} className="flex flex-wrap items-center gap-x-3 gap-y-1">
                <span className="font-medium">{one.label}</span>
                <span className="text-muted-foreground text-sm">{one.requires.join(' · ')}</span>
                {edit && (
                  <Button
                    size="sm"
                    className="ml-auto"
                    aria-label={`${one.label} 분류하기`}
                    onClick={() => edit(one)}
                  >
                    분류하기
                  </Button>
                )}
              </li>
            ))}
          </ul>
        </section>
      )}

      <section aria-labelledby="purposes-heading" className="mb-8">
        <div className="mb-3 flex items-center justify-between gap-2">
          <h2 id="purposes-heading" className="text-lg font-semibold">
            사용목적
          </h2>
          {canEdit && (
            <Button variant="outline" onClick={() => setPurpose('new')}>
              <Plus />
              사용목적 추가
            </Button>
          )}
        </div>
        <ErrorNotice error={moving.error} className="mb-3" />
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead>이름</TableHead>
              <TableHead>어떤 해석인가</TableHead>
              <TableHead>물성 모델</TableHead>
              {canEdit && <TableHead className="w-32" />}
            </TableRow>
          </TableHeader>
          <TableBody>
            {settings.purposes.map((one, at) => (
              <TableRow key={one.key}>
                <TableCell>
                  <span className="flex flex-wrap items-center gap-2">
                    {one.label}
                    {one.hidden && <Badge variant="outline">숨김</Badge>}
                    {one.empty && <Badge variant="outline">형식 없음 · 안 보임</Badge>}
                    {!one.builtin && <Badge variant="secondary">추가함</Badge>}
                  </span>
                </TableCell>
                <TableCell className="whitespace-normal">{one.hint}</TableCell>
                <TableCell className="whitespace-normal">{one.models}</TableCell>
                {canEdit && (
                  <TableCell className="text-right whitespace-nowrap">
                    <Button
                      variant="ghost"
                      size="icon"
                      aria-label={`${one.label} 위로`}
                      disabled={at === 0 || moving.busy}
                      onClick={() => move(at, -1)}
                    >
                      <ArrowUp />
                    </Button>
                    <Button
                      variant="ghost"
                      size="icon"
                      aria-label={`${one.label} 아래로`}
                      disabled={at === settings.purposes.length - 1 || moving.busy}
                      onClick={() => move(at, 1)}
                    >
                      <ArrowDown />
                    </Button>
                    <Button
                      variant="ghost"
                      size="icon"
                      aria-label={`${one.label} 고치기`}
                      onClick={() => setPurpose(one)}
                    >
                      <Pencil />
                    </Button>
                  </TableCell>
                )}
              </TableRow>
            ))}
          </TableBody>
        </Table>
      </section>

      <section aria-labelledby="formats-heading">
        <h2 id="formats-heading" className="text-lg font-semibold">
          카드 분류
        </h2>
        <p className="text-muted-foreground mb-3 text-sm">
          맞음: 그 목적에 맞는 카드. 기본: 파일은 나오지만 모자란 카드.
        </p>
        <FormatTable items={used} settings={settings} onEdit={edit} />
        {unused.length > 0 && (
          <div className="mt-4">
            <Button variant="ghost" size="sm" onClick={() => setUnusedShown(!unusedShown)}>
              {unusedShown ? '접기' : `쓰지 않는 기본 형식 ${unused.length}개 보기`}
            </Button>
            {unusedShown && <FormatTable items={unused} settings={settings} onEdit={edit} />}
          </div>
        )}
      </section>

      {purpose && (
        <PurposeDialog
          item={purpose === 'new' ? null : purpose}
          onDone={done}
          onClose={() => setPurpose(null)}
        />
      )}
      {format && (
        <FormatDialog item={format} settings={settings} onDone={done} onClose={() => setFormat(null)} />
      )}
    </div>
  )
}
