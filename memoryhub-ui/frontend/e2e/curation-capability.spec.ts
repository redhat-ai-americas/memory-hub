import { expect, test } from '@playwright/test';
import { mockBff } from './fixtures';

test('personal rule hits and draft preview use the shared curation API', async ({ page }) => {
  const bff = await mockBff(page, 'user');
  await page.goto('/#/curation?rule=rule-org');
  await expect(page.getByRole('button', { name: 'Test on sample' })).toBeVisible();
  await page.getByRole('button', { name: 'Test on sample' }).click();
  await page.getByPlaceholder('Paste text an agent might write…').fill('secret');
  await expect.poll(() => bff.calls.filter((call) => call === 'POST /api/rules/test').length).toBeGreaterThan(0);
  expect(bff.calls).toContain('GET /api/rules/matches');
  expect(bff.unknown).toEqual([]);
});

test('embedding draft compares with stored memories in the selected scope', async ({ page }) => {
  const bff = await mockBff(page, 'user');
  await page.goto('/#/curation?rule=new');
  await page.getByLabel('Type').selectOption('embedding');
  await expect(page.getByText('Similarity is checked against existing memories')).toBeVisible();
  await page.getByRole('button', { name: 'Test on sample' }).click();
  await page.getByPlaceholder('Paste text an agent might write…').fill('Calibration torque');
  await expect(page.getByText('cosine 0.96')).toBeVisible();
  expect(bff.unknown).toEqual([]);
});

test('administrator can scan and edit the live compaction policy', async ({ page }) => {
  const bff = await mockBff(page, 'admin');
  await page.goto('/#/curation');
  await page.getByRole('button', { name: 'Run batch scan now' }).click();
  await expect(page.getByText(/Scanned 12 memories/)).toBeVisible();
  await page.getByRole('button', { name: 'Edit' }).click();
  await page.getByLabel('Dreaming schedule').selectOption('Weekly 06:00');
  await page.getByRole('button', { name: 'Save · audited' }).click();
  await expect(page.getByText('Weekly 06:00')).toBeVisible();
  expect(bff.calls).toContain('POST /api/rules/scan');
  expect(bff.calls).toContain('PATCH /api/admin/settings');
  expect(bff.unknown).toEqual([]);
});
