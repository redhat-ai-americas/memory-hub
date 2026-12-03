import { expect, test } from '@playwright/test';
import { mockBff } from './fixtures';
import { createAccountsMock } from './accounts.fixtures';

test('admin sees RBAC roles without individual activity or personal data', async ({ page }) => {
  const bff = await mockBff(page, 'admin');
  await page.goto('/#/accounts');
  await expect(page.getByRole('heading', { level: 1 })).toHaveText('Users & access');
  await expect(page.getByRole('region', { name: 'People' })).toContainText('mchen');
  await expect(page.getByRole('region', { name: 'People' })).toContainText('External binding');
  await expect(page.getByText('Individual activity is hidden.')).toHaveCount(0);
  await expect(page.getByText('Dashboard administration never grants access to a person\'s memory or activity.')).toHaveCount(0);
  await expect(page.getByText(/Last sign.in|Last activity|memory count/i)).toHaveCount(0);
  await page.getByRole('tab', { name: 'Teams' }).click();
  await expect(page.getByRole('region', { name: 'Teams' })).toContainText('engineers');
  await page.getByRole('tab', { name: 'Sign-up & privacy policy' }).click();
  await expect(page.getByRole('region', { name: 'Sign-up and privacy policy' })).toContainText('OpenShift role assignments');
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

test('admin creates a one-time SSO invitation without leaking the code in the list', async ({ page }) => {
  const mock = createAccountsMock('admin');
  const bff = await mockBff(page, 'admin', undefined, [mock.fixture]);
  await page.goto('/#/accounts');
  await page.getByRole('tab', { name: 'Invites' }).click();
  await expect(page.getByRole('heading', { name: 'No invites yet' })).toBeVisible();
  await expect(page.getByText('Invited people skip the approval queue.')).toBeVisible();
  await page.getByRole('button', { name: 'Invite people' }).first().click();
  await page.getByLabel('SSO username').fill('alice');
  await page.getByRole('button', { name: 'Create invitation' }).click();
  await expect(page.getByLabel('Invitation link')).toHaveValue(new RegExp(mock.code));
  await expect(page.getByRole('region', { name: 'Invitations' })).toContainText('alice');
  expect(mock.invites[0]).not.toHaveProperty('code');
  expect(bff.unknown).toEqual([]);
});

test('invited SSO user accepts before having a dashboard role', async ({ page }) => {
  const mock = createAccountsMock('admin');
  mock.fixture.respond('admin', 'POST', '/api/accounts/invites', new URL('http://localhost/api/accounts/invites'), { username: 'alice' });
  const bff = await mockBff(page, 'user', undefined, [mock.fixture]);
  await page.goto(`/#/invite?code=${mock.code}`);
  await page.getByRole('button', { name: 'Accept invitation' }).click();
  await expect(page.getByRole('status')).toContainText('Access granted');
  expect(mock.calls.at(-1)).toEqual({ method: 'POST', path: '/api/invitations/accept', body: { code: mock.code } });
  expect(bff.unknown).toEqual([]);
});
