import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import DocumentsView from '../../src/components/DocumentsView.vue'
import MessageList from '../../src/components/MessageList.vue'
import * as api from '../../src/api/client'
import type { SourceItem } from '../../src/types'

vi.mock('../../src/api/client', () => ({
  listDocumentPage: vi.fn(), listTags: vi.fn(), listFolders: vi.fn(),
  getChunkDetail: vi.fn(), getSourcePreview: vi.fn(),
}))

const source: SourceItem = {
  source: '待索引审批说明.md', preview: '付款先校验审批条件。', citation_id: '来源1',
  knowledge_base_id: 'kb', document_id: 'pending-doc', chunk_id: 'source-preview:pending-doc:0',
  source_state: 'parsed', source_path: 'documents/pending-doc/chunk-0.txt',
  revision: 'document-v1:sha123', current_version_no: 1, input_hash: 'sha123',
  start_line: 1, end_line: 80, retrieval_channels: ['text'],
}
const mounted: ReturnType<typeof mount>[] = []

beforeEach(() => {
  vi.resetAllMocks()
  vi.mocked(api.listTags).mockResolvedValue([])
  vi.mocked(api.listFolders).mockResolvedValue([])
})
afterEach(() => { mounted.splice(0).forEach(wrapper => wrapper.unmount()) })

function messages(item: SourceItem = source) {
  const wrapper = mount(MessageList, { props: {
    messages: [{ id: 'answer', role: 'assistant', content: '付款先校验审批条件。[来源1]', status: 'completed', created_at: '', sources: [item] }],
    loading: false, sending: false, knowledgeBaseId: 'kb', knowledgeBases: [], documents: [], folders: [], tags: [],
    submitMessage: vi.fn().mockResolvedValue(true),
  } })
  mounted.push(wrapper)
  return wrapper
}

describe('source preparation before vector indexing', () => {
  it('shows that a pending document already supports keyword retrieval', async () => {
    vi.mocked(api.listDocumentPage).mockResolvedValue({ items: [{
      id: 'pending-doc', knowledge_base_id: 'kb', original_filename: '待索引审批说明.md', source_path: 'original.md',
      status: 'pending', source_search_ready: true, retrieval_status: 'keyword_ready',
      file_hash: 'sha123', file_size: 200, chunk_count: 0, current_version_no: 1, created_at: '', updated_at: '',
    }], total: 1, offset: 0, limit: 50 } as never)
    const wrapper = mount(DocumentsView, { props: { knowledgeBaseId: 'kb' } })
    mounted.push(wrapper)
    await flushPromises()
    expect(wrapper.text()).toContain('待索引审批说明.md')
    expect(wrapper.text()).toContain('等待处理')
    expect(wrapper.text()).toContain('已解析，可关键词检索')
  })

  it.each(['parsed', 'source_ready'])('opens %s evidence with the immutable source endpoint and reads the next page', async state => {
    const item = { ...source, source_state: state }
    vi.mocked(api.getSourcePreview)
      .mockResolvedValueOnce({ path: item.source_path!, content: '第一页原文：付款审批条件', start_line: 1, end_line: 100, revision: item.revision!, input_hash: item.input_hash!, source_state: state, verified: true, truncated: true })
      .mockResolvedValueOnce({ path: item.source_path!, content: '第二页原文：付款审批结论', start_line: 101, end_line: 145, revision: item.revision!, input_hash: item.input_hash!, source_state: state, verified: true, truncated: false })
    const wrapper = messages(item)
    expect(wrapper.find('.source-card').text()).toContain('文件检索 · 索引构建中')
    expect(wrapper.find('.source-card').text()).toContain('版本 document-v1:sha123')
    await wrapper.find('.source-card').trigger('click')
    await flushPromises()
    expect(api.getSourcePreview).toHaveBeenNthCalledWith(1, 'kb', item, 1)
    expect(api.getChunkDetail).not.toHaveBeenCalled()
    expect(wrapper.find('.source-drawer').text()).toContain('第一页原文')
    const next = wrapper.findAll('button').find(button => button.text() === '继续读取原文')!
    await next.trigger('click')
    await flushPromises()
    expect(api.getSourcePreview).toHaveBeenNthCalledWith(2, 'kb', item, 101)
    expect(wrapper.find('.source-drawer').text()).toContain('第二页原文')
    expect(wrapper.findAll('button').some(button => button.text() === '继续读取原文')).toBe(false)
  })

  it('shows a superseded-source error without falling back to a formal chunk request', async () => {
    vi.mocked(api.getSourcePreview).mockRejectedValue(new Error('该来源版本已更新或不可用，请重新提问'))
    const wrapper = messages()
    await wrapper.find('.source-card').trigger('click')
    await flushPromises()
    expect(wrapper.find('.source-drawer').text()).toContain('该来源版本已更新或不可用')
    expect(api.getChunkDetail).not.toHaveBeenCalled()
    expect(wrapper.findAll('button').some(button => button.text() === '继续读取原文')).toBe(false)
  })

  it('retains the existing chunk-detail route for an indexed source', async () => {
    const item = { source: '已入库文档.md', preview: '既有原文', document_id: 'ready-doc', chunk_id: 'ready-chunk' }
    vi.mocked(api.getChunkDetail).mockResolvedValue({ chunk_id: 'ready-chunk', document_id: 'ready-doc', document_name: item.source,
      chunk_index: 0, content: '原有已入库片段', page: null, section: null, images: [], previous: [], next: [] })
    const wrapper = messages(item)
    await wrapper.find('.source-card').trigger('click')
    await flushPromises()
    expect(api.getChunkDetail).toHaveBeenCalledWith('kb', 'ready-chunk', 1)
    expect(api.getSourcePreview).not.toHaveBeenCalled()
    expect(wrapper.find('.source-drawer').text()).toContain('原有已入库片段')
    expect(wrapper.find('.source-card').text()).not.toContain('索引构建中')
  })
})
