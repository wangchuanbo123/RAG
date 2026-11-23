import { flushPromises, mount } from '@vue/test-utils'
import { describe, expect, it, vi } from 'vitest'
import MessageList from '../../src/components/MessageList.vue'
import RetrievalDebugView from '../../src/components/RetrievalDebugView.vue'
import type { CodeSnippet, RetrievalDebugResult } from '../../src/types'
import * as api from '../../src/api/client'

vi.mock('../../src/api/client', () => ({ listDocuments: vi.fn(), debugRetrieval: vi.fn() }))

const snippet: CodeSnippet = {
  path: 'auth/users.py', content: 'def approve_user():\n    return True', language: 'python',
  start_line: 12, end_line: 13, line_scope: 'file', revision: 'commit-1', origin: 'repository', is_verbatim: true,
}

function mountSnippet(overrides: Partial<CodeSnippet> = {}) {
  return mount(MessageList, { props: {
    messages: [{ id: 'answer-1', role: 'assistant', content: '回答', status: 'completed', created_at: '', code_snippets: [{ ...snippet, ...overrides }] }],
    loading: false, sending: false, knowledgeBaseId: 'kb', knowledgeBases: [], documents: [], folders: [], tags: [],
    submitMessage: vi.fn().mockResolvedValue(true),
  } })
}

function debugResult(diagnostics: NonNullable<RetrievalDebugResult['route']['retrieval_diagnostics']>): RetrievalDebugResult {
  return {
    original_query: '调用分析', retrieval_queries: ['调用分析'], sources: [], context_preview: '源码证据',
    route: { method: 'rules', selected_channels: ['code'], requested_channels: ['code'], unavailable_channels: [], confidence: .9,
      reasons: ['问题包含代码意图'], strategy: 'standard',
      scope: { knowledge_base_ids: ['kb'], document_ids: [], tag_ids: [], folder_id: null, metadata: {} },
      retrieval_diagnostics: diagnostics,
    },
  }
}

async function runDebug(result: RetrievalDebugResult) {
  vi.mocked(api.listDocuments).mockResolvedValue([])
  vi.mocked(api.debugRetrieval).mockResolvedValue(result)
  const wrapper = mount(RetrievalDebugView, { props: { knowledgeBaseId: 'kb' } })
  await flushPromises()
  await wrapper.find('textarea').setValue('分析调用链')
  await wrapper.find('.query-card > button').trigger('click')
  await flushPromises()
  return wrapper
}

describe('code evidence presentation', () => {
  it('identifies a verified snapshot source and shows the actual location', () => {
    const wrapper = mountSnippet({ verified: true, snapshot_id: 'snapshot-1', content_hash: 'hash-1' })
    expect(wrapper.find('.code-artifact').text()).toContain('已核验源码')
    expect(wrapper.find('.code-artifact').text()).toContain('第 12–13 行')
    expect(wrapper.find('.code-artifact').text()).toContain('版本 commit-1')
    expect(wrapper.text()).not.toContain('源码归档不完整')
  })

  it('marks unverified excerpts without claiming the archive is incomplete', () => {
    const wrapper = mountSnippet({ verified: false, source_complete: false })
    expect(wrapper.find('.code-artifact').text()).toContain('未核验摘录')
    expect(wrapper.find('.code-artifact').text()).not.toContain('已核验源码')
    expect(wrapper.text()).not.toContain('源码归档不完整')
  })

  it('describes truncation and explicitly incomplete verified archives', () => {
    const wrapper = mountSnippet({ verified: true, source_complete: false, truncated: true })
    expect(wrapper.find('.code-artifact header small').text()).toContain('片段')
    expect(wrapper.find('.code-artifact header small').text()).toContain('源码归档不完整')
  })

  it('preserves historical snippets without assuming verification or completeness', () => {
    const wrapper = mountSnippet()
    expect(wrapper.find('.code-artifact').text()).toContain('原文代码')
    expect(wrapper.text()).not.toContain('未核验摘录')
    expect(wrapper.text()).not.toContain('源码归档不完整')
  })

  it('keeps generated code distinct from source evidence', () => {
    expect(mountSnippet({ is_verbatim: false, origin: 'generated' }).find('.code-artifact').text()).toContain('AI 生成')
  })

  it('shows code retrieval intent, graph budget and verified exploration evidence', async () => {
    const wrapper = await runDebug(debugResult([
      { channel: 'code', status: 'ok', code: 'code_query_plan', count: 0, elapsed_ms: 0, detail: { intent: 'relations', graph_hops: 2, use_graph: true } },
      { channel: 'code', status: 'ok', code: 'code_source_verified', count: 3, elapsed_ms: 4 },
      { channel: 'code', status: 'ok', code: 'code_agent_explored', count: 2, elapsed_ms: 20 },
    ]))
    const summary = wrapper.find('[aria-label="代码检索证据"]').text()
    expect(summary).toContain('调用与依赖分析')
    expect(summary).toContain('最多 2 跳')
    expect(summary).toContain('3 段')
    expect(summary).toContain('补充 2 段')
    expect(wrapper.text()).toContain('不生成最终答案')
    expect(wrapper.text()).toContain('复杂代码检索可能调用模型规划')
  })

  it('accepts serialized plan details and shows partial exploration accurately', async () => {
    const wrapper = await runDebug(debugResult([
      { channel: 'code', status: 'ok', code: 'code_query_plan', count: 0, elapsed_ms: 0, detail: JSON.stringify({ intent: 'investigation', graph_hops: 3, use_graph: true }) },
      { channel: 'code', status: 'degraded', code: 'code_agent_partial', count: 1, elapsed_ms: 20 },
    ]))
    expect(wrapper.find('.code-summary').text()).toContain('复杂问题排查')
    expect(wrapper.find('.code-summary').text()).toContain('补充 1 段（部分完成）')
  })

  it('does not invent code diagnostics for historical document-only results', async () => {
    const wrapper = await runDebug(debugResult([]))
    expect(wrapper.find('.code-summary').exists()).toBe(false)
  })
})
