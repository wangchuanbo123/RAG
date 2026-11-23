import { expect, test, type Page } from '@playwright/test'

async function signedOut(page: Page) {
  await page.route('**/api/v1/auth/me', route => route.fulfill({
    status: 401, contentType: 'application/json',
    body: JSON.stringify({ error: { code: 'UNAUTHORIZED', message: '未登录' } }),
  }))
  await page.goto('/')
  await expect(page.getByRole('button', { name: '登录', exact: true })).toBeVisible()
}

test('topology stays animated without caption or controls while login and registration fields stay usable', async ({ page }, testInfo) => {
  await page.setViewportSize({ width: 1440, height: 1000 })
  await signedOut(page)
  const topology = page.locator('[data-topology-state]')
  const node = page.locator('[data-topology-node]').first()
  await expect(topology).toHaveAttribute('data-topology-state', 'running')
  await expect(topology.locator('.topology-caption')).toHaveCount(0)
  await expect(topology.getByRole('button')).toHaveCount(0)
  await expect(page.getByText('知识拓扑 · 动态示意', { exact: true })).toHaveCount(0)
  const before = await node.getAttribute('transform')
  await expect.poll(() => node.getAttribute('transform')).not.toBe(before)
  await page.getByLabel('用户名', { exact: true }).fill('topology-user')
  await page.getByLabel('密码', { exact: true }).fill('Topology-pass-123')
  await expect(page.getByLabel('用户名', { exact: true })).toHaveValue('topology-user')
  await page.screenshot({ path: testInfo.outputPath('login-topology-desktop.png'), animations: 'disabled' })
  await page.getByRole('button', { name: '申请注册', exact: true }).click()
  await expect(page.getByLabel('确认密码', { exact: true })).toBeVisible()
  await expect(page.getByLabel('用户名', { exact: true })).toHaveValue('topology-user')
  await expect(topology).toHaveAttribute('data-topology-state', 'running')
  const later = await node.getAttribute('transform')
  await expect.poll(() => node.getAttribute('transform')).not.toBe(later)
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
})

test('topology remains animated with reduced motion and supports narrow screens', async ({ page }, testInfo) => {
  await page.emulateMedia({ reducedMotion: 'reduce' })
  await page.setViewportSize({ width: 390, height: 844 })
  await signedOut(page)
  const topology = page.locator('[data-topology-state]')
  const node = page.locator('[data-topology-node]').first()
  await expect(topology).toHaveAttribute('data-topology-state', 'running')
  await expect(topology.getByRole('button')).toHaveCount(0)
  await expect(topology.locator('.hub-orbit')).toHaveCSS('animation-duration', '32s')
  await expect(topology.locator('.hub-orbit')).toHaveCSS('animation-iteration-count', 'infinite')
  await expect(topology.locator('.hub-halo')).toHaveCSS('animation-duration', '6s')
  await expect(topology.locator('.hub-halo')).toHaveCSS('animation-iteration-count', 'infinite')
  const before = await node.getAttribute('transform')
  await expect.poll(() => node.getAttribute('transform')).not.toBe(before)
  await expect(topology.locator('svg').first()).toBeVisible()
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
  await page.screenshot({ path: testInfo.outputPath('login-topology-mobile.png'), fullPage: true, animations: 'disabled' })
  await page.setViewportSize({ width: 320, height: 740 })
  await page.getByRole('button', { name: '申请注册', exact: true }).click()
  await expect(page.getByLabel('确认密码', { exact: true })).toBeVisible()
  await page.getByRole('button', { name: '提交注册申请', exact: true }).scrollIntoViewIfNeeded()
  await expect(page.getByRole('button', { name: '提交注册申请', exact: true })).toBeInViewport()
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
})
