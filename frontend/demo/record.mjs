/**
 * 데모판이 돌려줄 응답을 녹화한다 — `node demo/record.mjs` (frontend 에서).
 *
 * **예시 데이터만 든 서버에 대고 돌린다. 운영 서버에 대고 돌리지 않는다** — 녹화한 것이
 * 그대로 데모 파일에 실린다. 그래서 이 PC 의 서버가 아니면 거절한다.
 *
 *   DEMO_BASE  http://localhost:8011   (기본)
 *   DEMO_USER · DEMO_PASSWORD          시스템 관리자 계정
 *   DEMO_BROWSER                       크로미움 경로(없으면 Playwright 의 것)
 *
 * 화면을 돌며 GET 응답을 받아 적고, 일반 모드가 부르는 계산(목적별 준비 상태 · 덱)은 경우의
 * 수를 다 불러 둔다. 서버에 쓰는 것은 「시험데이터로 만들기」 하나다 — 묶음마다 초안 카드가 생긴다.
 */
import { writeFileSync } from 'node:fs'
import { gzipSync } from 'node:zlib'
import { chromium } from 'playwright'

const BASE = process.env.DEMO_BASE ?? 'http://localhost:8011'
if (!/^http:\/\/(localhost|127\.0\.0\.1)(:\d+)?$/.test(BASE))
  throw new Error('이 PC 의 예시 서버만 녹화합니다.')
const { DEMO_USER, DEMO_PASSWORD } = process.env
if (!DEMO_USER || !DEMO_PASSWORD) throw new Error('DEMO_USER · DEMO_PASSWORD 를 주세요.')

/** 덱에 적어 두고 데모가 사용자의 MID 로 바꾸는 번호. */
const MID = 7391

const login = await fetch(`${BASE}/api/auth/login`, {
  method: 'POST',
  headers: { 'Content-Type': 'application/json' },
  body: JSON.stringify({ email: DEMO_USER, password: DEMO_PASSWORD }),
})
if (!login.ok) throw new Error(`로그인 실패 ${login.status}`)
const { access_token: token, ...session } = await login.json()

async function call(path, body) {
  const response = await fetch(`${BASE}/api${path}`, {
    method: body ? 'POST' : 'GET',
    headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${token}` },
    body: body && JSON.stringify(body),
  })
  if (!response.ok)
    throw Object.assign(new Error(`${path} ${response.status}`), {
      refusal: { status: response.status, body: await response.json() },
    })
  return response
}
const json = async (path, body) => (await call(path, body)).json()

/** 서버가 거절한 것(422)도 답이다 — 데모가 같은 말로 거절한다. */
const refused = (error) => {
  if (error.refusal?.status !== 422) throw error
  return { refused: error.refusal }
}

const get = {}
const keep = async (path) => (get[path] = await json(path))

// ── 일반 모드 ───────────────────────────────────────────────────────────────
const materials = (await json('/materials?limit=200')).items
const readiness = await json('/fitting/purpose-readiness', { material_ids: materials.map((m) => m.id) })
const units = await keep('/fitting/unit-systems')
await Promise.all(
  ['/fitting/purposes', '/fitting/formats', '/fitting/blocks', '/materials/parts/tree', '/materials/classifications', '/workspaces/options'].map(keep)
)

const layouts = {}
const exports = {}
const decks = {}
const seen = new Set()
/** 준비 상태 한 줄에서 갈 수 있는 화면을 전부 — 대체 재료 · 카드 · 파일. */
async function keepRow(row) {
  for (const purpose of row.purposes)
    for (const solver of purpose.solvers)
      if (solver.state !== 'ready')
        await keep(`/fitting/substitutes?material_id=${row.material_id}&purpose=${purpose.key}&solver=${solver.key}`)
  for (const solver of row.purposes.flatMap((one) => one.solvers))
    for (const format of solver.formats) {
      const book = row.catalog_material_id && !format.ready
      if (!book && !(format.ready && format.card_id)) continue
      const source = book ? row.catalog_material_id : format.card_id
      const key = `${source}|${format.key}`
      if (seen.has(key)) continue
      seen.add(key)
      if (!book && !get[`/fitting/cards/${source}`]) {
        await keep(`/fitting/cards/${source}`)
        await keep(`/fitting/cards/${source}/lineage`)
      }
      for (const unit of units) {
        const at = `${key}|${unit.key}`
        if (!book) {
          const asked = `format=${format.key}&units=${unit.key}`
          layouts[at] = await json(`/fitting/cards/${source}/export/layout?${asked}`)
          exports[at] = await call(`/fitting/cards/${source}/export?${asked}&mid=${MID}`).then(
            (response) => response.text(),
            refused
          )
        }
        try {
          decks[at] = await json('/fitting/decks/bom', {
            rows: [
              {
                mid: MID,
                name: row.material_name,
                material_id: book ? null : row.material_id,
                card_id: book ? null : source,
                format: book ? null : format.key,
                catalog_material_id: book ? source : null,
                synthesize: false,
              },
            ],
            format: format.key,
            units: unit.key,
          })
        } catch (error) {
          decks[at] = refused(error)
        }
      }
    }
}
for (const row of readiness) {
  await keep(`/materials/${row.material_id}`)
  await keep(`/materials/${row.material_id}/samples`)
  await keepRow(row)
}

// 시험데이터 단계 — 묶음을 통째로 고른 것만 담는다. 시험을 섞은 조합은 데모가 거절한다.
const testCards = []
for (const { material_id } of readiness) {
  let found
  for (const purpose of get['/fitting/purposes'])
    found = await keep(`/fitting/test-data?material_id=${material_id}&purpose=${purpose.key}`)
  for (const source of found.sources)
    for (const branch of source.branches)
      for (const bundle of branch.bundles)
        for (const stat of source.stats) {
          const runs = bundle.runs.map((one) => one.id)
          if (runs.length < source.min_runs || (stat.key !== 'mean' && runs.length < 2)) continue
          const pick = {
            material_id,
            // 카드의 내용은 목적과 무관하다. 채택한 시험만 있는 서버에서 녹화한다.
            purpose: 'static',
            test_type_key: source.key,
            orientation: branch.orientation,
            temperature_k: branch.temperature_k,
            test_run_ids: runs,
            stat: stat.key,
          }
          const card = await json('/fitting/test-data/card', pick)
          const [row] = await json('/fitting/purpose-readiness', {
            material_ids: [material_id],
            card_ids: [card.id],
          })
          testCards.push({ pick, card, row })
          await keepRow(row)
        }
}

// ── 화면을 돌며 받아 적기 ───────────────────────────────────────────────────
const browser = await chromium.launch({ executablePath: process.env.DEMO_BROWSER })
const page = await browser.newPage({ viewport: { width: 1440, height: 900 }, locale: 'ko-KR' })
const waiting = []
page.on('response', (response) => {
  const url = new URL(response.url())
  if (!url.pathname.startsWith('/api/') || url.pathname.startsWith('/api/auth/')) return
  if (response.request().method() !== 'GET' || !response.ok()) return
  if (!(response.headers()['content-type'] ?? '').includes('json')) return
  const key = url.pathname.slice(4) + url.search
  waiting.push(response.json().then((body) => (get[key] ??= body), () => undefined))
})
await page.goto(BASE)
await page.getByLabel('아이디').fill(DEMO_USER)
await page.getByLabel('비밀번호').fill(DEMO_PASSWORD)
await page.getByRole('button', { name: '로그인' }).click()
await page.waitForURL(/\/easy$/)

const commissions = (await json('/commissions')).items
const routes = [
  '/easy', '/easy/cards', '/easy/requests', '/easy/requests/new', '/easy/baskets', '/manage/requests',
  '/', '/materials', '/specimens', '/tests', '/cards', '/cards?asked=1', '/cards/bom-deck', '/compare',
  '/materials/declared-review', '/commissions', '/commissions/new', '/catalog', '/metrology', '/workbench',
  '/notifications', '/notices', '/guide', '/vocabulary', '/catalog/taxonomy', '/trash', '/me',
  '/settings/test-types', '/settings/formats', '/settings/export-profiles', '/settings/recipes',
  '/settings/connectors', '/members', '/admin/workspaces', '/admin/vocabulary', '/admin/formulas',
  '/admin/card-blocks',
  ...commissions.map((one) => `/commissions/${one.id}`),
  ...materials.map((one) => `/materials/${one.id}`),
]
/** 알림 수를 주기로 묻는 화면이라 조용해지기를 끝없이 기다리지 않는다. */
const settled = () => page.waitForLoadState('networkidle', { timeout: 4000 }).catch(() => undefined)
for (const route of routes) {
  await page.goto(BASE + route)
  await settled()
  // 재료 화면은 탭마다 따로 부른다.
  if (/^\/materials\/[0-9a-f]{8}-/.test(route))
    for (const tab of await page.getByRole('main').getByRole('tab').all()) {
      await tab.click({ timeout: 1500 }).catch(() => undefined)
      await settled()
    }
}
// 화면이 넘어가 버린 응답은 끝내 안 온다 — 기다리는 데 끝을 둔다.
await Promise.race([Promise.all(waiting), new Promise((done) => setTimeout(done, 5000))])

// 화면이 먼저 넘어가 놓친 것 — 고급 홈과 재료 화면의 탭.
for (const path of [
  '/test-runs?limit=8',
  '/test-runs?status=parsed&adopted=false&limit=1',
  '/test-runs?status=failed&limit=1',
  '/statistics/overview',
  '/statistics/divisions',
  '/audit/mine?limit=50',
  '/graph/overview',
  ...materials.flatMap(({ id }) => [
    `/fitting/cards?material_id=${id}`,
    `/materials/${id}/parts?limit=50&offset=0`,
    `/statistics/materials/${id}`,
  ]),
])
  if (!get[path]) await keep(path)
await browser.close()

// ── 저장 ───────────────────────────────────────────────────────────────────
// 사람 이름은 데모의 것으로. 로그인한 사람의 계정이 파일에 남지 않는다.
const recorded = { mid: MID, session, materials, readiness, layouts, exports, decks, get, testCards }
const text = JSON.stringify(recorded)
  .replaceAll(session.user.display_name, '데모 사용자')
  .replaceAll('DEMO-DP590_예시', 'DP590_냉연')
  .replaceAll('DEMO-DP590', 'DP590')
writeFileSync(new URL('./recorded.json.gz', import.meta.url), gzipSync(text, { level: 9 }))
console.log(Object.keys(get).length, 'GET', Object.keys(decks).length, 'decks', text.length, 'bytes')
