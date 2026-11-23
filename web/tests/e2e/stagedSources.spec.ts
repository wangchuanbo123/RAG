import { expect, test, type Page } from '@playwright/test'

async function stagedWorkspace(page: Page, options: { expired?: boolean } = {}) {
  const requests: string[] = []
  const source = {
    source: '付款审核说明.md', preview: '付款先校验审批条件。', citation_id: '来源1',
    knowledge_base_id: 'kb', document_id: 'pending-doc', chunk_id: 'source-preview:pending-doc:0',
    source_state: 'parsed', source_path: 'documents/pending-doc/chunk-0.txt',
    revision: 'document-v1:sha123', current_version_no: 1, input_hash: 'sha123',
    start_line: 1, end_line: 100, retrieval_channels: ['text'],
  }
  const document = { id: 'pending-doc', knowledge_base_id: 'kb', original_filename: source.source,
    source_path: 'original.md', status: 'pending', file_hash: 'sha123', file_size: 500,
    source_search_ready: true, retrieval_status: 'keyword_ready', chunk_count: 0, current_version_no: 1,
    created_at: '2026-11-23T01:00:00Z', updated_at: '2026-11-23T01:00:00Z' }
  await page.route('**/api/v1/**', async route => {
    const url = new URL(route.request().url())
    const path = url.pathname.replace('/api/v1', '')
    requests.push(path + url.search)
    const ok = (body: unknown) => route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(body) })
    if (path === '/auth/me') return ok({ id: 'user', username: 'lin', display_name: '林知', role: 'admin', is_active: true })
    if (path === '/knowledge-bases') return ok([{ id: 'kb', name: '早期检索测试库', slug: 'early', is_active: true, is_default: true,
      current_user_role: 'owner', capabilities: { can_read: true, can_edit: true, can_manage_members: true, can_archive: true } }])
    if (path === '/conversations') return ok([{ id: 'pending-question', knowledge_base_id: 'kb', title: '未向量化资料问答', created_at: '', updated_at: '' }])
    if (path === '/conversations/pending-question') return ok({ id: 'pending-question', knowledge_base_id: 'kb', title: '未向量化资料问答', messages: [
      { id: 'answer', role: 'assistant', content: '付款先校验审批条件。[来源1]', status: 'completed', created_at: '', sources: [source] },
    ] })
    if (path.endsWith('/documents/page')) return ok({ items: [document], total: 1, offset: 0, limit: 50 })
    if (path.endsWith('/documents')) return ok([document])
    if (path.endsWith('/source-preview')) {
      expect(url.searchParams.get('path')).toBe(source.source_path)
      expect(url.searchParams.get('input_hash')).toBe(source.input_hash)
      expect(url.searchParams.get('revision')).toBe(source.revision)
      expect(url.searchParams.get('max_lines')).toBe('100')
      if (options.expired) return route.fulfill({ status: 404, contentType: 'application/json', body: JSON.stringify({ error: { code: 'NOT_FOUND', message: '该来源版本已更新或不可用，请重新提问' } }) })
      const next = Number(url.searchParams.get('start_line')) > 100
      return ok({ path: source.source_path, content: next ? '后续原文：符合审批条件后放款。' : '待索引原文：付款先校验审批条件。',
        start_line: next ? 101 : 1, end_line: next ? 125 : 100, revision: source.revision, input_hash: source.input_hash,
        source_state: 'parsed', verified: true, truncated: !next })
    }
    return ok([])
  })
  return requests
}

test('pending document exposes keyword readiness and its answer opens source pages before vectorization', async ({ page }) => {
  const requests = await stagedWorkspace(page)
  await page.goto('/#page=documents&kb=kb')
  await expect(page.locator('.admin-page')).toContainText('付款审核说明.md')
  await expect(page.locator('.admin-page')).toContainText('已解析，可关键词检索')
  await page.goto('/#page=chat&kb=kb&conversation=pending-question')
  await expect(page.locator('.source-card')).toContainText('文件检索 · 索引构建中')
  await expect(page.locator('.source-card')).toContainText('版本 document-v1:sha123')
  await page.locator('.source-card').click()
  await expect(page.locator('.source-drawer')).toContainText('待索引原文：付款先校验审批条件。')
  await page.getByRole('button', { name: '继续读取原文', exact: true }).click()
  await expect(page.locator('.source-drawer')).toContainText('后续原文：符合审批条件后放款。')
  expect(requests.filter(path => path.includes('/source-preview'))).toHaveLength(2)
  expect(requests.some(path => path.includes('/chunks/'))).toBe(false)
})

test('an expired source version reports unavailability instead of reading another version', async ({ page }) => {
  const requests = await stagedWorkspace(page, { expired: true })
  await page.goto('/#page=chat&kb=kb&conversation=pending-question')
  await page.locator('.source-card').click()
  await expect(page.locator('.source-drawer')).toContainText('该来源版本已更新或不可用')
  expect(requests.some(path => path.includes('/chunks/'))).toBe(false)
  await expect(page.getByRole('button', { name: '继续读取原文', exact: true })).toHaveCount(0)
})
