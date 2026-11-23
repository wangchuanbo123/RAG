import { mount } from '@vue/test-utils'
import { nextTick } from 'vue'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import LoginTopology from '../../src/components/LoginTopology.vue'

let frames: Map<number, FrameRequestCallback>
let frameId: number
let hidden: boolean
let motionQuery: MediaQueryList
let observed: { callback: IntersectionObserverCallback; disconnect: ReturnType<typeof vi.fn> } | undefined

beforeEach(() => {
  frames = new Map(); frameId = 0; hidden = false; observed = undefined
  vi.spyOn(document, 'hidden', 'get').mockImplementation(() => hidden)
  vi.stubGlobal('requestAnimationFrame', vi.fn((callback: FrameRequestCallback) => {
    const id = ++frameId; frames.set(id, callback); return id
  }))
  vi.stubGlobal('cancelAnimationFrame', vi.fn((id: number) => { frames.delete(id) }))
  motionQuery = {
    matches: false,
    addEventListener: vi.fn(),
    removeEventListener: vi.fn(),
  } as unknown as MediaQueryList
  vi.stubGlobal('matchMedia', vi.fn(() => motionQuery))
  vi.stubGlobal('IntersectionObserver', class {
    callback: IntersectionObserverCallback
    disconnect = vi.fn()
    observe = vi.fn()
    constructor(callback: IntersectionObserverCallback) { this.callback = callback; observed = this }
  })
})

async function advance(timestamp: number) {
  const callbacks = [...frames.values()]
  frames.clear()
  callbacks.forEach(callback => callback(timestamp))
  await nextTick()
}

describe('login topology motion', () => {
  it('moves connected nodes and their link endpoints together', async () => {
    const wrapper = mount(LoginTopology)
    await nextTick()
    const node = wrapper.find('[data-topology-node]')
    const beforeNode = node.attributes('transform')
    const beforeLink = wrapper.find('.topology-links path').attributes('d')
    await advance(50); await advance(100)
    expect(node.attributes('transform')).not.toBe(beforeNode)
    expect(wrapper.find('.topology-links path').attributes('d')).not.toBe(beforeLink)
    expect(wrapper.attributes('data-topology-state')).toBe('running')
    wrapper.unmount()
  })

  it('keeps motion running without caption or pause controls', async () => {
    const wrapper = mount(LoginTopology)
    await nextTick()
    await advance(50); await advance(100)
    const position = wrapper.find('[data-topology-node]').attributes('transform')
    expect(wrapper.find('.topology-caption').exists()).toBe(false)
    expect(wrapper.find('button').exists()).toBe(false)
    expect(wrapper.text()).not.toContain('知识拓扑 · 动态示意')
    expect(wrapper.attributes('data-topology-state')).toBe('running')
    expect(frames.size).toBe(1)
    await advance(200)
    expect(wrapper.find('[data-topology-node]').attributes('transform')).not.toBe(position)
    wrapper.unmount()
  })

  it('keeps the requested motion enabled with the system reduced motion setting', async () => {
    Object.defineProperty(motionQuery, 'matches', { value: true })
    const wrapper = mount(LoginTopology)
    await nextTick()
    const position = wrapper.find('[data-topology-node]').attributes('transform')
    expect(wrapper.attributes('data-topology-state')).toBe('running')
    expect(frames.size).toBe(1)
    await advance(50); await advance(100)
    expect(wrapper.find('[data-topology-node]').attributes('transform')).not.toBe(position)
    expect(wrapper.find('button').exists()).toBe(false)
    wrapper.unmount()
    expect(frames.size).toBe(0)
  })

  it('suspends hidden or offscreen work and releases observers on unmount', async () => {
    const wrapper = mount(LoginTopology)
    await nextTick()
    hidden = true
    document.dispatchEvent(new Event('visibilitychange'))
    await nextTick()
    expect(frames.size).toBe(0)
    hidden = false
    document.dispatchEvent(new Event('visibilitychange'))
    await nextTick()
    expect(frames.size).toBe(1)
    observed!.callback([{ isIntersecting: false } as IntersectionObserverEntry], {} as IntersectionObserver)
    await nextTick()
    expect(frames.size).toBe(0)
    observed!.callback([{ isIntersecting: true } as IntersectionObserverEntry], {} as IntersectionObserver)
    await nextTick()
    expect(frames.size).toBe(1)
    wrapper.unmount()
    expect(frames.size).toBe(0)
    expect(observed!.disconnect).toHaveBeenCalledOnce()
  })
})
