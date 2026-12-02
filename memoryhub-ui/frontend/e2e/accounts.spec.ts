import { expect, test } from '@playwright/test';
import { mockBff } from './fixtures';
import { createAccountsMock } from './accounts.fixtures';

test('admin sees RBAC roles without individual activity or personal data', async ({ page }) => {
  const bff = await mockBff(page, 'admin');
  await page.goto('/#/accounts');
  await expect(page.getByRole('heading', { level: 1 })).toHaveText('Users & access');
  await expect(page.getByRole('region', { name: 'People' })).toContainText('mchen');
  await expect(page.getByRole('region', { name: 'People' })).toContainText('External binding');
  await expect(page.getByText('Individual activity is hidden.')).toBeVisible();
  await expect(page.getByText(/Last sign.in|Last activity|memory count/i)).toHaveCount(0);
  await page.getByRole('tab', { name: /Groups/ }).click();
  await expect(page.getByRole('region', { name: 'Group grants' })).toContainText('engineers');
  await page.getByRole('tab', { name: 'Access policy' }).click();
  await expect(page.getByRole('region', { name: 'Access policy' })).toContainText('OpenShift RBAC');
  expect(bff.unknown).toEqual([]);
});

test('admin changes a direct role and suspends a profile', async ({ page }) => {
  const mock = createAccountsMock('admin');
  const bff = await mockBff(page, 'admin', undefined, [mock.fixture]);
  page.on('dialog', (dialog) => void dialog.accept());
  await page.goto('/#/accounts');
  const row = page.getByRole('row', { name: /mchen/ });
  await row.getByRole('button', { name: 'Grant admin' }).click();
  await expect(row).toContainText('Platform admin');
  await row.getByRole('button', { name: 'Suspend profile' }).click();
  await expect(row).toContainText('Suspended');
  expect(mock.calls).toEqual([
    { method: 'PUT', path: '/api/accounts/grants/mchen', body: { role: 'admin' } },
    { method: 'PATCH', path: '/api/accounts/p-user', body: { status: 'disabled' } },
  ]);
  expect(bff.unknown).toEqual([]);
});

test('external and own grants cannot be changed from the table', async ({ page }) => {
  const bff = await mockBff(page, 'admin');
  await page.goto('/#/accounts');
  await expect(page.getByRole('row', { name: /jlee/ }).getByRole('button')).toHaveCount(0);
  await expect(page.getByRole('row', { name: /dosei/ })).toContainText('Your account');
  await expect(page.getByRole('row', { name: /dosei/ }).getByRole('button')).toHaveCount(0);
  expect(bff.unknown).toEqual([]);
});
