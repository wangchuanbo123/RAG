import { computed } from 'vue'
import { flushPromises, mount } from '@vue/test-utils'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import cytoscape from 'cytoscape'
import CodeGraphView from '../../src/components/CodeGraphView.vue'
import { knowledgeBaseKey } from '../../src/composables/usePermissions'
import type { CodeRelation, CodeSymbol } from '../../src/types'
import * as api from '../../src/api/client'

vi.mock('../../src/api/client')
vi.mock('cytoscape', () => ({ default: vi.fn() }))

const symbol = (id: string): CodeSymbol => ({
  id, snapshot_id: 'snapshot', file_id: 'file', path: 'orders.py', language: 'python', kind: 'function',
  name: id, qualified_name: `orders.${id}`, signature: null, start_line: 1, end_line: 4,
  source_excerpt: `def ${id}(): pass`, metadata: {},
})
const relation = (id: string, target: string | null): CodeRelation => ({
  id, source: 'create_order', source_name: 'create_order', target, target_name: target || 'external_payment',
  relation_type: 'CALLS', confidence: 0.9, resolution_status: target ? 'resolved' : 'unresolved',
  path: 'orders.py', start_line: 3, end_line: 3,
})
const render = () => mount(CodeGraphView, {
  props: { knowledgeBaseId: 'kb' },
  global: { provide: { [knowledgeBaseKey as symbol]: computed(() => ({ capabilities: { can_edit: true } })) } },
})
function canvas() { return vi.mocked(cytoscape).mock.results.at(-1)!.value }
async function selectSymbol() {
  const wrapper = render(); await flushPromises()
  await wrapper.get('[aria-label="代码符号关键词"]').setValue('order')
  await wrapper.get('form').trigger('submit'); await flushPromises()
  await wrapper.get('.symbol').trigger('click'); await flushPromises()
  return wrapper
}

beforeEach(() => {
  vi.resetAllMocks()
  vi.mocked(cytoscape).mockImplementation(() => ({
    destroy: vi.fn(), on: vi.fn(), resize: vi.fn(), fit: vi.fn(), style: vi.fn(),
    zoom: vi.fn(() => 1), minZoom: () => 0.1, maxZoom: () => 4,
  } as never))
  vi.mocked(api.getCodeGraphStats).mockResolvedValue({ active_snapshot_id: 'snapshot', revision: 'main', files: 1, symbols: 2, relations: 3, resolved_relations: 2 })
  vi.mocked(api.searchCodeSymbols).mockResolvedValue([symbol('create_order')])
  vi.mocked(api.getCodeSubgraph).mockResolvedValue({
    nodes: [symbol('create_order'), symbol('validate_order')],
    edges: [relation('call', 'validate_order'), relation('unresolved', null), relation('outside-scope', 'not-returned')],
  })
})

describe('code relationship canvas', () => {
  it('draws only returned nodes and valid endpoints while retaining unresolved source diagnostics', async () => {
    const wrapper = await selectSymbol()
    const options = vi.mocked(cytoscape).mock.calls[0][0]!
    const elements = options.elements as Array<{ data: Record<string, unknown> }>
    expect(elements.filter(item => !item.data.source).map(item => item.data.id)).toEqual(['create_order', 'validate_order'])
    expect(elements.filter(item => item.data.source).map(item => item.data.relationId)).toEqual(['call'])
    expect(wrapper.findAll('.relation')).toHaveLength(3)
    expect(wrapper.get('.relations-section').text()).toContain('external_payment')
    expect(wrapper.get('.graph-stage-heading').text()).toContain('2 个符号 · 1 条已解析关系')
    wrapper.unmount()
  })

  it('changes the canvas theme without refetching data and exposes working viewport controls', async () => {
    const wrapper = await selectSymbol(), cy = canvas()
    await wrapper.get('[aria-label="放大代码关系图"]').trigger('click')
    expect(cy.zoom).toHaveBeenCalledWith(expect.objectContaining({ level: 1.25 }))
    await wrapper.get('[aria-label="代码关系图适应画布"]').trigger('click')
    expect(cy.fit).toHaveBeenCalled()
    await wrapper.get('[aria-label="代码关系图切换深色画布"]').trigger('click')
    expect(wrapper.get('.code-graph-stage').classes()).toContain('canvas-dark')
    expect(cy.style).toHaveBeenCalled()
    expect(api.getCodeSubgraph).toHaveBeenCalledTimes(1)
    wrapper.unmount()
    expect(cy.destroy).toHaveBeenCalled()
  })

  it('uses a clicked returned symbol to explore its actual subgraph and replaces the old canvas', async () => {
    const wrapper = await selectSymbol(), previous = canvas()
    const nodeTap = previous.on.mock.calls.find((call: unknown[]) => call[0] === 'tap' && call[1] === 'node')[2]
    nodeTap({ target: { id: () => 'validate_order' } }); await flushPromises()
    expect(api.getCodeSubgraph).toHaveBeenLastCalledWith('kb', ['validate_order'])
    expect(wrapper.get('.selected-symbol').text()).toContain('orders.validate_order')
    expect(previous.destroy).toHaveBeenCalled()
    wrapper.unmount()
  })
})
