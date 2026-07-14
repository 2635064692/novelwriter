/**
 * Atlas world graph (Graphiti read path · Path U) — deterministic route mocks.
 * Covers: seed→render, satellite hop via center_uuid, edge→inspector, write→4xx.
 */
import { test, expect, type Page, type Route } from '@playwright/test'
import { mockAuthRoutes, ensureLoggedIn } from '../fixtures/api-helpers'

const CENTER_UUID = 'aaaaaaaa-bbbb-cccc-dddd-111111111111'
const PEER_UUID = 'bbbbbbbb-cccc-dddd-eeee-222222222222'
const EDGE_UUID = 'cccccccc-dddd-eeee-ffff-333333333333'
const RIVAL_UUID = 'dddddddd-eeee-ffff-aaaa-444444444444'
const EDGE2_UUID = 'eeeeeeee-ffff-aaaa-bbbb-555555555555'

const TS = '2026-01-01T00:00:00Z'

function entity(id: string, name: string, novelId = 1) {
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
  id: string,
  sourceId: string,
  targetId: string,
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

const CENTER = entity(CENTER_UUID, 'Hero')
const PEER = entity(PEER_UUID, 'Mentor')
const REL = relationship(EDGE_UUID, CENTER_UUID, PEER_UUID, '师徒')

const PEER_AS_CENTER_NODES = [PEER, CENTER, entity(RIVAL_UUID, 'Rival')]
const PEER_AS_CENTER_EDGES = [
  relationship(EDGE_UUID, CENTER_UUID, PEER_UUID, '师徒'),
  relationship(EDGE2_UUID, PEER_UUID, RIVAL_UUID, '敌对'),
]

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

  // SQL lists still used by side nav / draft panels (int ids separate from graph)
  await page.route('**/api/novels/1/world/entities**', async (route) => {
    if (route.request().method() === 'GET') {
      return fulfillJson(route, [
        { ...CENTER, id: 1001 },
        { ...PEER, id: 1002 },
      ])
    }
    return fulfillJson(
      route,
      { detail: { code: 'world_entity_rel_writes_disabled', message: 'writes disabled' } },
      403,
    )
  })

  await page.route('**/api/novels/1/world/relationships**', async (route) => {
    if (route.request().method() === 'GET') {
      return fulfillJson(route, [{ ...REL, id: 2001, source_id: 1001, target_id: 1002 }])
    }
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

  await page.route('**/api/novels/1/world/copilot/**', async (route) => {
    if (route.request().method() === 'GET') return fulfillJson(route, { items: [], total: 0, page: 1, page_size: 20, total_pages: 0 })
    return route.abort('blockedbyclient')
  })
}

async function mockGraphRoutes(page: Page, counters: { seed: number; nodes: string[]; edges: string[] }) {
  await page.route('**/api/novels/1/world/graph/catalog', async (route) => {
    if (route.request().method() !== 'GET') return route.abort('blockedbyclient')
    return fulfillJson(route, [CENTER, PEER])
  })

  await page.route('**/api/novels/1/world/graph/seed', async (route) => {
    if (route.request().method() !== 'GET') return route.abort('blockedbyclient')
    counters.seed += 1
    return fulfillJson(route, CENTER)
  })

  await page.route('**/api/novels/1/world/graph/nodes**', async (route) => {
    if (route.request().method() !== 'GET') return route.abort('blockedbyclient')
    const url = new URL(route.request().url())
    const centerUuid = url.searchParams.get('center_uuid') || ''
    counters.nodes.push(centerUuid)
    if (centerUuid === PEER_UUID) {
      return fulfillJson(route, PEER_AS_CENTER_NODES)
    }
    return fulfillJson(route, [CENTER, PEER])
  })

  await page.route('**/api/novels/1/world/graph/edges**', async (route) => {
    if (route.request().method() !== 'GET') return route.abort('blockedbyclient')
    const url = new URL(route.request().url())
    const centerUuid = url.searchParams.get('center_uuid') || ''
    counters.edges.push(centerUuid)
    if (centerUuid === PEER_UUID) {
      return fulfillJson(route, PEER_AS_CENTER_EDGES)
    }
    return fulfillJson(route, [REL])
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
      path: '/novels/1/atlas?tab=relationships',
    })

    await expect(page.getByText('Hero', { exact: true }).first()).toBeVisible({ timeout: 15000 })
    await expect(page.getByText('Mentor', { exact: true }).first()).toBeVisible()
    expect(counters.seed).toBeGreaterThanOrEqual(1)
    expect(counters.nodes).toContain(CENTER_UUID)

    await page.getByText('Mentor', { exact: true }).first().click()
    await expect.poll(() => counters.nodes.includes(PEER_UUID)).toBe(true)

    await page.getByText('师徒', { exact: true }).first().click()
    await expect(page.getByTestId('relationship-inspector')).toBeVisible()

    const writeResp = await page.request.post('/api/novels/1/world/relationships', {
      data: { source_id: 1, target_id: 2, label: 'x' },
    })
    expect(writeResp.status()).toBe(403)
  })
})
