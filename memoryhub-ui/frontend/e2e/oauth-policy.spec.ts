import { expect, test } from '@playwright/test';
import { mockBff } from './fixtures';
import { createOauthPolicyMock } from './oauth-policy.fixtures';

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
