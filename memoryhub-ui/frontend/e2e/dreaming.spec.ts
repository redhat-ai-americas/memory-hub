import { expect, test } from '@playwright/test';
import { mockBff } from './fixtures';

const labs = (key: string, payload: unknown) => key === 'GET /api/me'
  ? { ...(payload as object), labs: true } : payload;

test('Dreaming runs with Labs enabled and writes one curated summary', async ({ page }) => {
  const bff = await mockBff(page, 'user', labs);
  await page.goto('/#/hygiene');
  await expect(page.getByRole('navigation', { name: 'Primary' }).getByRole('link', { name: 'Dreaming' })).toBeVisible();
  await page.getByRole('button', { name: 'Run now' }).first().click();
  await expect(page.getByRole('heading', { name: 'Consolidate Atlas' })).toBeVisible();
  await page.getByRole('button', { name: 'Write summary' }).first().click();
  await page.getByLabel('Summary').fill('Atlas needs weekly torque calibration');
  await page.getByRole('dialog').getByRole('button', { name: 'Write summary' }).click();
  await expect(page.getByText('Consolidated memory written').first()).toBeVisible();
  expect(bff.calls.filter((call) => call.includes('/insights/'))).toHaveLength(1);
  expect(bff.calls).not.toContain('POST /api/memories');
  expect(bff.unknown).toEqual([]);
});

test('contradiction insight links to the existing review path', async ({ page }) => {
  const bff = await mockBff(page, 'user', labs);
  await page.goto('/#/hygiene');
  await page.getByRole('button', { name: 'Run now' }).first().click();
  await page.getByRole('button', { name: 'Review', exact: true }).click();
  await expect(page).toHaveURL(/#\/memory\/.+contradictions/);
  expect(bff.calls.some((call) => call.includes('/insights/'))).toBe(false);
});
