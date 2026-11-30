import { expect, test } from '@playwright/test'

import { installMockApi } from './mock-api'

test('管理员登录后可见全部导航并能退出', async ({ page }) => {
  await installMockApi(page)
  await page.goto('/login')
  await page.getByLabel('用户名').fill('admin')
  await page.getByLabel('密码').fill('admin123')
  await page.getByRole('button', { name: '登录' }).click()

  await expect(page.getByRole('link', { name: /政策数据库/ })).toBeVisible()
  await expect(page.getByRole('button', { name: '系统管理' })).toBeVisible()
  await expect(page.getByRole('link', { name: /权限管理/ })).toBeVisible()
  await expect(page.getByRole('link', { name: '系统配置' })).toBeVisible()
  await expect(page.getByRole('link', { name: 'AI 接入' })).toBeVisible()
  await expect(page.getByText('v0.e2e')).toBeVisible()

  await page.getByRole('link', { name: '政策图谱' }).click()
  await expect(page).toHaveURL(/\/graph$/)
  await expect(page.getByRole('heading', { name: '政策图谱' })).toBeVisible()
  await expect(page.getByTestId('timeline-point')).toHaveCount(3)

  await page.getByRole('tab', { name: '政策时间轴' }).click()
  await expect(page.getByRole('heading', { name: '政策时间轴' })).toBeVisible()
  await expect(page.getByText('3 个节点', { exact: true })).toBeVisible()
  await page.getByRole('tab', { name: '政策图谱' }).click()
  await expect(page.getByTestId('timeline-point')).toHaveCount(3)

  await page.getByRole('button', { name: '退出登录' }).click()
  await expect(page).toHaveURL(/\/login$/)
})
