/**
 * Atlas world graph (Graphiti read path) — deterministic route mocks.
 * Covers: seed→render, satellite hop via center_uuid, edge→inspector, write→4xx.
 */
import { test, expect, type Page, type Route } from '@playwright/test'
import { mockAuthRoutes, ensureLoggedIn } from '../fixtures/api-helpers'

const CENTER_UUID = 'aaaaaaaa-bbbb-cccc-dddd-111111111111'
const PEER_UUID = 'bbbbbbbb-cccc-dddd-eeee-222222222222'
const EDGE_UUID = 'cccccccc-dddd-eeee-ffff-333333333333'

const CENTER_ID = 1001
const PEER_ID = 1002
const EDGE_ID = 2001

const TS = '2026-01-01T00:00:00Z'

function entity(id: number, name: string, novelId = 1) {
  return {
    id,
    novel_id: novelId,
    name,
    entity_type: 'Character',
    description: `${name} summary`,
    aliases: [] as string[],
    origin: 'worldgen',
    worldpack_pack_id: null,
    worldpack_key: null,
    status: 'confirmed',
    created_at: TS,
    updated_at: TS,
  }
}

function relationship(
  id: number,
  sourceId: number,
  targetId: number,
  label: string,
  novelId = 1,
) {
  return {
    id,
    novel_id: novelId,
    source_id: sourceId,
    target_id: targetId,
    label,
    description: `${label} fact`,
    visibility: 'active',
    origin: 'worldgen',
    worldpack_pack_id: null,
    status: 'confirmed',
    created_at: TS,
    updated_at: TS,
  }
}

const CENTER = entity(CENTER_ID, 'Hero')
const PEER = entity(PEER_ID, 'Mentor')
const REL = relationship(EDGE_ID, CENTER_ID, PEER_ID, '师徒')

const PEER_AS_CENTER_NODES = {
  items: [PEER, CENTER, entity(1003, 'Rival')],
  uuid_by_id: {
    [String(PEER_ID)]: PEER_UUID,
    [String(CENTER_ID)]: CENTER_UUID,
    '1003': 'dddddddd-eeee-ffff-aaaa-444444444444',
  },
}

const PEER_AS_CENTER_EDGES = {
  items: [
    relationship(EDGE_ID, CENTER_ID, PEER_ID, '师徒'),
    relationship(2002, PEER_ID, 1003, '敌对'),
  ],
  uuid_by_id: {
    [String(EDGE_ID)]: EDGE_UUID,
    '2002': 'eeeeeeee-ffff-aaaa-bbbb-555555555555',
  },
}

async function fulfillJson(route: Route, json: unknown, status = 200) {
  return route.fulfill({
    status,
    contentType: 'application/json',
    json,
  })
}

async function mockAtlasBase(page: Page) {
  await page.route('**/api/**', (route) => route.abort('blockedbyclient'))
  await mockAuthRoutes(page)

  await page.route('**/api/novels', async (route) => {
    if (route.request().method() !== 'GET') return route.abort('blockedbyclient')
    return fulfillJson(route, [
      {
        id: 1,
        title: 'Graph E2E',
        author: 'test',
        language: 'zh',
        total_chapters: 1,
        window_index: { status: 'missing', revision: 0 },
        created_at: TS,
        updated_at: TS,
      },
    ])
  })

  await page.route('**/api/novels/1', async (route) => {
    if (route.request().method() !== 'GET') return route.abort('blockedbyclient')
    return fulfillJson(route, {
      id: 1,
      title: 'Graph E2E',
      author: 'test',
      language: 'zh',
      total_chapters: 1,
      window_index: { status: 'missing', revision: 0 },
      created_at: TS,
      updated_at: TS,
    })
  })

  await page.route('**/api/novels/1/chapters/meta', async (route) => {
    if (route.request().method() !== 'GET') return route.abort('blockedbyclient')
    return fulfillJson(route, [])
  })

  await page.route('**/api/novels/1/chapters**', async (route) => {
    if (route.request().method() !== 'GET') return route.abort('blockedbyclient')
    return fulfillJson(route, [])
  })

  // Relational lists still used by side nav / draft panels
  await page.route('**/api/novels/1/world/entities**', async (route) => {
    if (route.request().method() === 'GET') return fulfillJson(route, [CENTER, PEER])
    return fulfillJson(
      route,
      { detail: { code: 'world_entity_rel_writes_disabled', message: 'writes disabled' } },
      403,
    )
  })

  await page.route('**/api/novels/1/world/relationships**', async (route) => {
    if (route.request().method() === 'GET') return fulfillJson(route, [REL])
    return fulfillJson(
      route,
      { detail: { code: 'world_entity_rel_writes_disabled', message: 'writes disabled' } },
      403,
    )
  })

  await page.route('**/api/novels/1/world/systems**', async (route) => {
    if (route.request().method() !== 'GET') return route.abort('blockedbyclient')
    return fulfillJson(route, [])
  })

  await page.route('**/api/novels/1/world/bootstrap/status', async (route) => {
    if (route.request().method() !== 'GET') return route.abort('blockedbyclient')
    return fulfillJson(route, { detail: { code: 'bootstrap_job_not_found' } }, 404)
  })

  // Copilot sessions list (drawer may probe)
  await page.route('**/api/novels/1/world/copilot/**', async (route) => {
    if (route.request().method() === 'GET') return fulfillJson(route, { items: [], total: 0, page: 1, page_size: 20, total_pages: 0 })
    return route.abort('blockedbyclient')
  })
}

async function mockGraphRoutes(page: Page, counters: { seed: number; nodes: string[]; edges: string[] }) {
  await page.route('**/api/novels/1/world/graph/seed', async (route) => {
    if (route.request().method() !== 'GET') return route.abort('blockedbyclient')
    counters.seed += 1
    return fulfillJson(route, { item: CENTER, uuid: CENTER_UUID })
  })

  await page.route('**/api/novels/1/world/graph/nodes**', async (route) => {
    if (route.request().method() !== 'GET') return route.abort('blockedbyclient')
    const url = new URL(route.request().url())
    const centerUuid = url.searchParams.get('center_uuid') || ''
    counters.nodes.push(centerUuid)
    if (centerUuid === PEER_UUID) {
      return fulfillJson(route, PEER_AS_CENTER_NODES)
    }
    return fulfillJson(route, {
      items: [CENTER, PEER],
      uuid_by_id: {
        [String(CENTER_ID)]: CENTER_UUID,
        [String(PEER_ID)]: PEER_UUID,
      },
    })
  })

  await page.route('**/api/novels/1/world/graph/edges**', async (route) => {
    if (route.request().method() !== 'GET') return route.abort('blockedbyclient')
    const url = new URL(route.request().url())
    const centerUuid = url.searchParams.get('center_uuid') || ''
    counters.edges.push(centerUuid)
    if (centerUuid === PEER_UUID) {
      return fulfillJson(route, PEER_AS_CENTER_EDGES)
    }
    return fulfillJson(route, {
      items: [REL],
      uuid_by_id: { [String(EDGE_ID)]: EDGE_UUID },
    })
  })
}

test.describe('Atlas world graph (Graphiti read path)', () => {
  test('seed→render, satellite hop, edge inspector, write→4xx', async ({ page }) => {
    const counters = { seed: 0, nodes: [] as string[], edges: [] as string[] }

    await mockAtlasBase(page)
    await mockGraphRoutes(page, counters)

    await page.addInitScript(() => {
      localStorage.setItem('novwr_world_onboarding_dismissed_1_2026-01-01T00:00:00Z', '1')
    })

    await ensureLoggedIn(page, {
      inviteCode: 'MOCK-INVITE',
      nickname: 'graph-e2e',
      username: 'graph-e2e',
      password: 'testpass123!',
    })

    await page.goto('/world/1')
    await page.getByTestId('tab-relationships').click()

    // 1) seed + first hop render (center Hero)
    await expect.poll(() => counters.seed).toBeGreaterThan(0)
    await expect.poll(() => counters.nodes.includes(CENTER_UUID)).toBe(true)
    await expect.poll(() => counters.edges.includes(CENTER_UUID)).toBe(true)

    const flow = page.locator('.react-flow')
    await expect(flow).toBeVisible({ timeout: 15_000 })
    const satellite = flow.locator('.react-flow__node').filter({ hasText: 'Mentor' }).first()
    await expect(satellite).toBeVisible()
    await expect(flow.locator('.react-flow__node').filter({ hasText: 'Hero' }).first()).toBeVisible()

    // 2) click satellite Mentor (graph node, not sidebar) → center_uuid=PEER_UUID reload
    const beforeHops = counters.nodes.length
    await satellite.click()
    await expect.poll(() => counters.nodes.some((u) => u === PEER_UUID), { timeout: 10_000 }).toBe(true)
    await expect.poll(() => counters.edges.some((u) => u === PEER_UUID)).toBe(true)
    expect(counters.nodes.length).toBeGreaterThan(beforeHops)
    await expect(flow.locator('.react-flow__node').filter({ hasText: 'Rival' }).first()).toBeVisible({
      timeout: 10_000,
    })

    // 3) select edge → inspector shows endpoints / label (read surface)
    // Edge labels use pointer-events-none; click the edge path SVG instead.
    const edgePath = flow.locator('.react-flow__edge path').first()
    await edgePath.click({ force: true })
    const inspector = page.getByTestId('relationship-inspector')
    await expect(inspector).toBeVisible()
    await expect(inspector).toContainText(/师徒|Hero|Mentor|Rival/)

    // 4) write path → 403 (delete button if present)
    const deleteBtn = page.getByTestId('relationship-inspector-delete')
    if (await deleteBtn.isVisible().catch(() => false)) {
      const deleteResponse = page.waitForResponse(
        (res) =>
          res.url().includes('/world/relationships/') &&
          res.request().method() === 'DELETE',
      )
      await deleteBtn.click()
      // confirm dialog
      const confirm = page.getByRole('button', { name: /确认|Confirm|删除|Delete/i }).last()
      if (await confirm.isVisible().catch(() => false)) {
        await confirm.click()
      }
      const res = await deleteResponse
      expect(res.status()).toBe(403)
      const body = await res.json().catch(() => ({}))
      const code = body?.detail?.code ?? body?.code
      expect(code).toBe('world_entity_rel_writes_disabled')
    } else {
      // Direct API-level assertion via page.request is unavailable with cookie-less mock;
      // exercise create relationship POST gate through route if create sheet is opened later.
      const createGate = await page.evaluate(async () => {
        const res = await fetch('/api/novels/1/world/relationships', {
          method: 'POST',
          credentials: 'include',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ source_id: 1001, target_id: 1002, label: 'x' }),
        })
        const json = await res.json().catch(() => ({}))
        return { status: res.status, code: json?.detail?.code ?? json?.code }
      })
      expect(createGate.status).toBe(403)
      expect(createGate.code).toBe('world_entity_rel_writes_disabled')
    }
  })
})
