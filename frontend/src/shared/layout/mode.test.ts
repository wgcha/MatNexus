import { describe, expect, it } from 'vitest'

import { modeOf } from '@/shared/layout/mode'

describe('modeOf', () => {
  it('일반 주소는 저장값과 무관하게 일반이다', () => {
    expect(modeOf('/easy', 'advanced', true)).toBe('easy')
    expect(modeOf('/easy/cards', 'manage', true)).toBe('easy')
  })

  it('기존 화면은 고급이다 — 첫 접속에서 링크로 바로 열어도', () => {
    expect(modeOf('/materials/abc', null, false)).toBe('advanced')
    expect(modeOf('/materials/abc', 'easy', false)).toBe('advanced')
    expect(modeOf('/commissions', 'easy', false)).toBe('advanced')
    expect(modeOf('/commissions/new', 'easy', false)).toBe('advanced')
  })

  it('공용 화면은 있던 모드를 지킨다', () => {
    expect(modeOf('/guide', 'easy', false)).toBe('easy')
    expect(modeOf('/commissions/123', 'easy', false)).toBe('easy')
    expect(modeOf('/guide', 'advanced', false)).toBe('advanced')
  })

  it('관리는 권한자에게만 — 권한을 잃으면 저장값이 남아도 고급이다', () => {
    expect(modeOf('/cards', 'manage', true)).toBe('manage')
    expect(modeOf('/cards', 'manage', false)).toBe('advanced')
    expect(modeOf('/manage/requests', 'easy', true)).toBe('manage')
    expect(modeOf('/manage/requests', 'easy', false)).toBe('advanced')
  })
})
