import { describe, expect, it } from 'vitest'

import { flowHref, flowParams, readFlow } from '@/modules/easy/flow'

const read = (text: string) => readFlow(new URLSearchParams(text))

describe('주소에 담긴 흐름', () => {
  it('쓴 것을 그대로 읽는다', () => {
    const flow = read('step=card&m=a,b&purpose=drop&solver=dyna')
    expect(flow).toMatchObject({ step: 'card', materials: ['a', 'b'], multi: true, purpose: 'drop' })
    expect(readFlow(flowParams(flow))).toEqual(flow)
  })

  it('앞 단계가 비면 거기로 돌아간다', () => {
    expect(read('step=card').step).toBe('material')
    expect(read('step=card&m=a').step).toBe('purpose')
    expect(read('step=card&m=a&purpose=drop').step).toBe('solver')
  })

  it('지난 단계로 가도 고른 것은 남는다', () => {
    expect(read('m=a&purpose=drop&solver=dyna')).toMatchObject({ step: 'material', solver: 'dyna' })
  })

  it('무엇 대신 보는지가 주소에 남는다', () => {
    expect(read('step=card&m=b&purpose=drop&solver=dyna&instead=a').instead).toBe('a')
    expect(read('m=b').instead).toBe('')
  })

  it('시험데이터는 안 골라도 되는 단계다 — 전에 보낸 링크가 그대로 열린다', () => {
    expect(read('step=card&m=a&purpose=drop&solver=dyna')).toMatchObject({ step: 'card', cards: [] })
    expect(read('step=data&m=a&purpose=drop&cards=x').cards).toEqual(['x'])
  })

  it('검색어를 주소에 안전하게 적는다', () => {
    expect(new URL(flowHref({ q: 'PC/ABS & 유리' }), 'http://x').searchParams.get('q')).toBe(
      'PC/ABS & 유리'
    )
  })
})
