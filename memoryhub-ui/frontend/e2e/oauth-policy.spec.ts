import { expect, test } from '@playwright/test';
import { mockBff } from './fixtures';
import { createOauthPolicyMock } from './oauth-policy.fixtures';

test('admin client table hides a personal agent’s last use and owner name', async ({ page }) => {
  const bff = await mockBff(page, 'admin', (key, payload) => key === 'GET /api/clients'
    ? (payload as Record<string, unknown>[]).map((client) => ({ ...client,
      bound: client.identity_type === 'user',
      status: client.identity_type === 'user' ? null : 'active',
      last_used_at: '2026-11-18T12:00:00Z',
    })) : payload);
  await page.goto('/#/clients');
  const table = page.getByRole('table');
  await expect(table.getByRole('columnheader', { name: 'Last used' })).toBeVisible();
  const personal = table.getByRole('row').filter({ hasText: 'claude-code-mchen' });
  await expect(personal).toContainText('Bound to a person');
  await expect(personal).toContainText('Not visible');
  await expect(table.getByRole('row').filter({ hasText: 'curator-agent' })).toContainText('You');
  expect(bff.unknown).toEqual([]);
});

test('admin inspects named keys without seeing a personal agent’s activity', async ({ page }) => {
  const mock = createOauthPolicyMock('admin');
  const bff = await mockBff(page, 'admin', undefined, [mock.fixture]);
  await page.goto('/#/clients');
  await page.getByRole('tab', { name: 'API keys' }).click();
  const directory = page.getByRole('region', { name: 'Tenant service API keys' });
  await expect(directory).toContainText('1 total');
  await expect(directory).toContainText('CI runner');
  await expect(directory).not.toContainText('Maya laptop');
  await page.getByLabel('Client', { exact: true }).selectOption('claude-code-mchen');
  const table = page.getByRole('region', { name: 'Named API keys' });
  await expect(table).toContainText('User agent key');
  await expect(table).toContainText('Not visible');
  await expect(table).not.toContainText('Maya laptop');
  await expect(table).not.toContainText('by mchen');
  await page.getByLabel('Client', { exact: true }).selectOption('curator-agent');
  await expect(table).toContainText('CI runner');
  await page.getByRole('button', { name: 'New API key' }).click();
  await page.getByRole('dialog').getByLabel('Label').fill('Build runner');
  await page.getByRole('dialog').getByRole('button', { name: 'Issue key' }).click();
  await expect(page.getByRole('status').filter({ hasText: 'Build runner' })).toContainText('mh-key-new-secret');
  await table.getByRole('row').filter({ hasText: 'Build runner' }).getByRole('button', { name: 'Revoke' }).click();
  await page.getByRole('dialog').getByRole('button', { name: 'Revoke key' }).click();
  await expect(table.getByRole('row').filter({ hasText: 'Build runner' })).toContainText('Revoked');
  expect(bff.unknown).toEqual([]);
});

test('admin sees the enforced client policy', async ({ page }) => {
  const bff = await mockBff(page, 'admin');
  await page.goto('/#/clients');
  await page.getByRole('tab', { name: 'Client policy' }).click();
  const panel = page.getByRole('region', { name: 'Client policy' });
  await expect(panel).toContainText('OAuth and API keys');
  await expect(panel).toContainText('90 days');
  await expect(panel).toContainText('memory:read:organizational');
  expect(bff.unknown).toEqual([]);
});

test('issuer is pending until signed proof is accepted, then can be disabled', async ({ page }) => {
  const mock = createOauthPolicyMock('admin');
  const bff = await mockBff(page, 'admin', undefined, [mock.fixture]);
  page.on('dialog', (dialog) => void dialog.accept());
  await page.goto('/#/clients');
  await page.getByRole('tab', { name: 'Trusted issuers' }).click();
  await page.getByLabel('Issuer URL').fill('https://issuer.example.test');
  await page.getByLabel('Audience').fill('memoryhub');
  await page.getByLabel('Public JWKS JSON').fill('{"keys":[{"kid":"key-a"}]}');
  await page.getByRole('button', { name: 'Register issuer' }).click();
  await expect(page.getByText('Pending proof')).toBeVisible();
  await page.getByLabel('Signed proof token').fill('bad-proof');
  await page.getByRole('button', { name: 'Verify ownership' }).click();
  await expect(page.getByText('Issuer proof token is invalid')).toBeVisible();
  await expect(page.getByText('Pending proof')).toBeVisible();
  await page.getByLabel('Signed proof token').fill('signed-proof');
  await page.getByRole('button', { name: 'Verify ownership' }).click();
  await expect(page.getByText('Verified', { exact: true })).toBeVisible();
  await page.getByRole('button', { name: 'Disable issuer' }).click();
  await expect(page.getByText('Pending proof')).toBeVisible();
  expect(mock.calls).toEqual([
    'POST /api/clients/issuers', 'POST /api/clients/issuers/issuer-1/verify',
    'POST /api/clients/issuers/issuer-1/verify', 'POST /api/clients/issuers/issuer-1/disable',
  ]);
  expect(bff.unknown).toEqual([]);
});
