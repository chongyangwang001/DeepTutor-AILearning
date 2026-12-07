import { expect, test } from '@playwright/test'

test.beforeEach(async ({ page }) => {
  await page.addInitScript(() => localStorage.setItem('deeptutor-organization-token', 'test-token'))
  const campuses: Record<string, unknown>[] = [{
    id: 'old-campus', name: '已有校区', code: 'OLD', status: 'active',
    device_limit: 1, has_admin: false,
  }]
  await page.route('**/api/v1/commercial/organization/**', async route => {
    const request = route.request()
    const path = new URL(request.url()).pathname
    if (path.endsWith('/dashboard')) {
      return route.fulfill({ json: {
        organization: { id: 'org-test', name: '测试机构', status: 'active', balance: 100 },
        campuses, usage: {},
      } })
    }
    if (path.endsWith('/ledger')) return route.fulfill({ json: [] })
    if (request.method() === 'POST' && path.endsWith('/campuses')) {
      const body = request.postDataJSON()
      if (body.code === 'DUPLICATE') {
        return route.fulfill({ status: 409, json: { detail: '校区编码或管理员登录账号已存在' } })
      }
      campuses.push({ id: 'new-campus', ...body, status: 'active', has_admin: true })
      return route.fulfill({ status: 201, json: { id: 'new-campus' } })
    }
    if (request.method() === 'POST' && path.endsWith('/old-campus/admin-account')) {
      campuses[0].has_admin = true
      return route.fulfill({ status: 201, json: { ok: true } })
    }
    // Never send test writes to the user's backend.
    return route.fulfill({ status: 500, json: { detail: 'Unexpected test request' } })
  })
  await page.goto('/organization')
  await expect(page.getByText('测试机构', { exact: true })).toBeVisible()
})

async function fillAdministrator(page: import('@playwright/test').Page) {
  await page.getByLabel('管理员姓名', { exact: true }).fill('测试负责人')
  await page.getByLabel(/^管理员登录账号/).fill('test-admin')
  await page.getByLabel(/^管理员初始密码/).fill('test-password-123')
}

test('organization creates a campus and can enter it after onboarding', async ({ page }) => {
  await page.getByRole('button', { name: '新增校区', exact: true }).click()
  await page.getByLabel('校区名称', { exact: true }).fill('新建校区')
  await page.getByLabel(/^校区编码/).fill('NEW_CAMPUS')
  await fillAdministrator(page)
  await page.getByRole('button', { name: '创建校区和管理员', exact: true }).click()
  const row = page.getByRole('row').filter({ hasText: '新建校区' })
  await expect(row.getByText('已设置', { exact: true })).toBeVisible()
  await expect(row.getByRole('button', { name: '进入校区', exact: true })).toBeEnabled()
  await expect(page.getByLabel('管理员初始密码')).toHaveCount(0)
})

test('existing campus without an administrator can be initialized', async ({ page }) => {
  const row = page.getByRole('row').filter({ hasText: '已有校区' })
  await row.getByRole('button', { name: '创建管理员', exact: true }).click()
  await expect(page.getByLabel('校区名称', { exact: true })).toHaveCount(0)
  await fillAdministrator(page)
  await page.getByRole('button', { name: '创建校区管理员', exact: true }).click()
  await expect(row.getByText('已设置', { exact: true })).toBeVisible()
  await expect(row.getByRole('button', { name: '进入校区', exact: true })).toBeEnabled()
})

test('creation error preserves the form and allows correction', async ({ page }) => {
  await page.getByRole('button', { name: '新增校区', exact: true }).click()
  await page.getByLabel('校区名称', { exact: true }).fill('新建校区')
  await page.getByLabel(/^校区编码/).fill('DUPLICATE')
  await fillAdministrator(page)
  await page.getByRole('button', { name: '创建校区和管理员', exact: true }).click()
  await expect(page.getByRole('alert').filter({ hasText: '已存在' })).toBeVisible()
  await expect(page.getByLabel('校区名称', { exact: true })).toHaveValue('新建校区')
  await page.getByLabel(/^校区编码/).fill('CORRECTED')
  await page.getByRole('button', { name: '创建校区和管理员', exact: true }).click()
  await expect(page.getByRole('row').filter({ hasText: 'CORRECTED' })).toBeVisible()
})
