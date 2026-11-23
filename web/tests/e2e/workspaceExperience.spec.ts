import { expect, test, type Page } from '@playwright/test'

// This fixture is isolated to browser tests; product data is never seeded.
async function workspaceApi(page: Page) {
  const nodes = [
    ['platform', '研发知识平台', 'SYSTEM'], ['order', '订单服务', 'SYSTEM'],
    ['payment', '支付服务', 'SYSTEM'], ['inventory', '库存管理', 'SYSTEM'],
    ['team', '产品研发团队', 'ORGANIZATION'], ['guide', '研发协作手册', 'DOCUMENT'],
    ['review', '代码评审', 'CONCEPT'], ['owner', '项目负责人', 'PERSON'],
    ['shipping', '物流服务', 'SYSTEM'], ['quality', '质量保障', 'CONCEPT'],
    ['search', '智能检索', 'CONCEPT'], ['release', '版本发布', 'CONCEPT'],
  ].map(([id, label, entity_type]) => ({ id, label, entity_type, description: `${label}的授权知识与来源。`, mention_count: 3 }))
  const edges = [['platform', 'order'], ['platform', 'payment'], ['platform', 'inventory'], ['platform', 'team'], ['team', 'owner'], ['team', 'guide'], ['guide', 'review'], ['order', 'shipping'], ['payment', 'quality'], ['platform', 'search'], ['review', 'release'], ['order', 'payment']].map(([source, target], i) => ({
    id: `edge-${i}`, source, target, predicate: 'RELATED_TO', confidence: .94,
    evidence: [{ chunk_id: 'chunk', document_id: 'doc-0', quote: '研发知识平台连接订单、支付与产品研发团队。', confidence: .94 }],
  }))
  const documents = ['研发协作手册.pdf', '订单服务接口规范.md', '产品架构设计.docx', '支付系统技术方案.md'].map((original_filename, i) => ({
    id: `doc-${i}`, original_filename, status: 'ready', file_size: 24576 + i * 1024,
    chunk_count: 18 + i, current_version_no: 1, created_at: '2026-11-20T02:00:00Z', updated_at: '2026-11-20T02:00:00Z',
    file_hash: `hash-${i}`, knowledge_base_id: 'kb', source_path: `docs/${original_filename}`,
  }))
  const symbols = ['create_order', 'validate_payment', 'reserve_inventory'].map((name, i) => ({
    id: `symbol-${i}`, snapshot_id: 'snapshot', file_id: 'file', path: 'services/order.py', language: 'python',
    kind: 'function', name, qualified_name: `order.${name}`, signature: `def ${name}(request):`,
    start_line: 12 + i * 10, end_line: 20 + i * 10, source_excerpt: `def ${name}(request):\n    return process(request)`, functional_summary: null, metadata: {},
  }))
  await page.route('**/api/v1/**', async route => {
    const path = new URL(route.request().url()).pathname.replace('/api/v1', '')
    const ok = (body: unknown) => route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(body) })
    if (path === '/auth/me') return ok({ id: 'user', username: 'lin', display_name: '林知', role: 'admin', is_active: true })
    if (path === '/knowledge-bases') return ok([{ id: 'kb', name: '产品研发知识库', slug: 'product', description: '连接产品、文档与代码', is_active: true, is_default: true, current_user_role: 'owner', capabilities: { can_read: true, can_edit: true, can_manage_members: true, can_archive: true } }])
    if (path === '/users') return ok([{ id: 'user', username: 'lin', display_name: '林知', role: 'admin', is_active: true, registration_status: 'approved', created_at: '2026-11-20T02:00:00Z' }])
    if (path.endsWith('/code-graph/stats')) return ok({ active_snapshot_id: 'snapshot', revision: 'main@a19d23e', files: 28, symbols: 132, relations: 76, resolved_relations: 74 })
    if (path.endsWith('/code-graph/symbols')) return ok(symbols)
    if (path.endsWith('/code-graph/subgraph')) return ok({ nodes: symbols, edges: symbols.slice(1).map((symbol, i) => ({ id: `call-${i}`, source: symbols[0].id, target: symbol.id, source_name: symbols[0].name, target_name: symbol.name, relation_type: 'CALLS', confidence: 1, resolution_status: 'resolved', path: 'services/order.py', start_line: 15, end_line: 15 })) })
    if (path.endsWith('/knowledge-graph/stats')) return ok({ entities: nodes.length, relations: edges.length, mentions: 36, evidence: edges.length, aliases: 4, active_corrections: 0, conflict_corrections: 0 })
    if (path.endsWith('/knowledge-graph/filter-preview')) return ok({ nodes, edges, summary: '已连接产品研发知识库中的系统、团队与文档。', plan: { version: 1, principles: [] }, warnings: [], unapplied_principles: [], schema_fingerprint: 'schema', stats: { total_nodes: nodes.length, total_edges: edges.length, matched_nodes: nodes.length, matched_edges: edges.length, returned_nodes: nodes.length, returned_edges: edges.length, truncated: false } })
    if (path.endsWith('/knowledge-graph/schemas')) return ok([{ id: 'schema', graph_kind: 'general', version: 1, status: 'active', entity_types_json: ['SYSTEM', 'ORGANIZATION', 'DOCUMENT', 'CONCEPT', 'PERSON'], relation_types_json: ['RELATED_TO'], normalization_rules_json: {}, generation_method: 'manual', generation_summary_json: {}, source_document_ids_json: [], graph_profiles_json: null, extraction_prompt: null }])
    if (path.endsWith('/documents/page')) return ok({ items: documents, total: documents.length, limit: 50, offset: 0 })
    if (path.endsWith('/documents/tag-map')) return ok({})
    if (path.endsWith('/documents')) return ok(documents)
    return ok([])
  })
}

test('navigation collapses on desktop and opens as a keyboard dismissible mobile drawer', async ({ page }) => {
  await workspaceApi(page)
  await page.goto('/#page=documents&kb=kb')
  await expect(page.locator('.admin-page')).toBeVisible()
  const toggle = page.getByRole('button', { name: '切换导航', exact: true })
  await toggle.click()
  await expect(toggle).toHaveAttribute('aria-expanded', 'false')
  await expect.poll(async () => (await page.locator('.main-nav').boundingBox())?.width || 0).toBeLessThan(100)
  await page.getByRole('button', { name: '知识图谱', exact: true }).click()
  await expect(page.locator('.canvas-card')).toBeVisible()
  await page.setViewportSize({ width: 390, height: 844 })
  await toggle.click()
  await expect(page.getByRole('button', { name: '代码图谱', exact: true })).toBeVisible()
  await page.keyboard.press('Escape')
  await expect(toggle).toHaveAttribute('aria-expanded', 'false')
  await toggle.click()
  await page.getByRole('button', { name: '代码图谱', exact: true }).click()
  await expect(page.locator('.code-page')).toBeVisible()
  await expect(toggle).toHaveAttribute('aria-expanded', 'false')
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true)
})

test('knowledge and code canvases render real fixture relationships with usable view controls', async ({ page }, testInfo) => {
  await page.setViewportSize({ width: 1512, height: 1000 })
  await workspaceApi(page)
  await page.goto('/#page=graph&kb=kb')
  await expect(page.locator('.cy-canvas canvas').first()).toBeVisible()
  await page.getByRole('button', { name: '知识图谱适应画布', exact: true }).click()
  await page.getByRole('button', { name: '知识图谱切换深色画布', exact: true }).click()
  await expect(page.locator('.canvas-card')).toHaveClass(/canvas-dark/)
  await page.locator('.canvas-card').scrollIntoViewIfNeeded()
  await page.screenshot({ path: testInfo.outputPath('knowledge-graph-dark.png'), animations: 'disabled' })
  await page.getByRole('button', { name: '知识图谱切换浅色画布', exact: true }).click()
  await page.screenshot({ path: testInfo.outputPath('knowledge-graph-light.png'), animations: 'disabled' })
  await page.getByRole('button', { name: '全屏知识图谱', exact: true }).click()
  await expect(page.getByRole('toolbar', { name: '知识图谱画布操作', exact: true })).toBeVisible()
  await expect.poll(() => page.evaluate(() => !!document.fullscreenElement)).toBe(true)
  await page.getByRole('button', { name: '全屏知识图谱', exact: true }).click()
  await expect.poll(() => page.evaluate(() => !!document.fullscreenElement)).toBe(false)
  await page.getByRole('button', { name: '代码图谱', exact: true }).click()
  await page.getByLabel('代码符号关键词').fill('order')
  await page.getByRole('button', { name: '检索', exact: true }).click()
  await page.locator('.symbol').first().click()
  await expect(page.locator('.code-graph-stage canvas').first()).toBeVisible()
  await expect(page.locator('.relation')).toHaveCount(2)
  await page.getByRole('button', { name: '代码关系图适应画布', exact: true }).click()
  await page.screenshot({ path: testInfo.outputPath('code-graph-desktop.png') })
  await page.setViewportSize({ width: 390, height: 844 })
  await page.screenshot({ path: testInfo.outputPath('code-graph-mobile.png') })
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true)
})

test('chat, documents and account pages share the refreshed workspace on desktop and mobile', async ({ page }, testInfo) => {
  await page.setViewportSize({ width: 1512, height: 1000 })
  await workspaceApi(page)
  for (const destination of ['chat', 'documents', 'users']) {
    await page.goto(`/#page=${destination}&kb=kb`)
    await expect(page.locator(destination === 'chat' ? '.chat-main' : destination === 'documents' ? '.admin-page' : '.users-page')).toBeVisible()
    if (destination === 'documents') await expect(page.getByText('研发协作手册.pdf', { exact: true })).toBeVisible()
    if (destination === 'users') await expect(page.locator('.account-list')).toContainText('lin')
    await page.screenshot({ path: testInfo.outputPath(`${destination}-desktop.png`) })
  }
  await page.setViewportSize({ width: 390, height: 844 })
  await page.goto('/#page=chat&kb=kb')
  await expect(page.locator('.chat-main')).toBeVisible()
  await page.screenshot({ path: testInfo.outputPath('chat-mobile.png') })
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true)
})
