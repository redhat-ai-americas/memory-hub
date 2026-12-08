import { expect, test } from '@playwright/test';
import { mockBff } from './fixtures';

const labs = (key: string, payload: unknown) => key === 'GET /api/me'
  ? { ...(payload as object), labs: true } : payload;

test('Knowledge appears with Labs and living pages cite visible memories', async ({ page }) => {
  const bff = await mockBff(page, 'user', labs);
  await page.goto('/#/knowledge');
  await expect(page.getByRole('navigation', { name: 'Primary' }).getByRole('link', { name: 'Knowledge' })).toBeVisible();
  await page.getByRole('link', { name: /atlas-planner/ }).first().click();
  await expect(page.getByText('Atlas torque setting is 17 Nm').first()).toBeVisible();
  await page.goto('/#/knowledge/shared');
  await expect(page.getByText('Atlas torque setting', { exact: true })).toBeVisible();
  expect(bff.unknown).toEqual([]);
});

test('text document creates a provenance-backed memory', async ({ page }) => {
  const bff = await mockBff(page, 'user', labs);
  await page.goto('/#/knowledge/documents');
  await page.getByRole('button', { name: 'Add document' }).click();
  await page.getByLabel('Title').fill('Atlas procedure');
  await page.getByLabel('Text').fill('Calibrate the Atlas motor weekly');
  await page.getByRole('dialog').getByRole('button', { name: 'Add document' }).click();
  await expect(page.getByRole('heading', { level: 1 })).toContainText('Atlas procedure');
  await page.getByRole('checkbox', { name: 'Passage 1' }).check();
  await page.getByRole('button', { name: 'Write 1 memory' }).click();
  await page.getByRole('dialog').getByRole('button', { name: 'Write', exact: true }).click();
  expect(bff.calls).toContain('POST /api/documents');
  expect(bff.calls.some((call) => call.endsWith('/memories'))).toBe(true);
  expect(bff.unknown).toEqual([]);
});

test('context pack creates and saves a named reusable selection', async ({ page }) => {
  const bff = await mockBff(page, 'user', labs);
  await page.goto('/#/knowledge/packs');
  await page.getByRole('button', { name: 'New pack' }).click();
  await expect(page.getByRole('heading', { level: 1 })).toContainText('New context pack');
  await page.getByLabel('Name').fill('Atlas support');
  await page.getByRole('button', { name: 'Save changes' }).click();
  await expect(page.getByRole('heading', { level: 1 })).toContainText('Atlas support');
  expect(bff.calls).toContain('POST /api/context-packs');
  expect(bff.calls.some((call) => call.startsWith('PATCH /api/context-packs/'))).toBe(true);
  expect(bff.unknown).toEqual([]);
});
