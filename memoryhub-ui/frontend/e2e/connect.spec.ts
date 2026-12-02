import { expect, test } from '@playwright/test';
import { mockBff } from './fixtures';

test('Connect uses the deployment endpoints and the selected project', async ({ page }) => {
  const bff = await mockBff(page, 'user');
  await page.goto('/#/identities?view=connect');
  await expect(page.getByText('https://mcp.memory.test/mcp/').first()).toBeVisible();
  await page.getByLabel('Project').selectOption('atlas-planner');
  await page.getByLabel('Host format').selectOption('agents-md');
  await expect(page.locator('pre')).toContainText('memoryhub config init --format agents-md --project atlas-planner');
  expect(bff.unknown).toEqual([]);
});

test('Connection check shows honest partial results and history', async ({ page }) => {
  const bff = await mockBff(page, 'user');
  await page.goto('/#/identities?view=verify');
  await expect(page.getByText('No check has run yet.')).toBeVisible();
  await page.getByRole('button', { name: 'Run check' }).click();
  await expect(page.getByRole('status')).toContainText('partial');
  await expect(page.getByText('Host tool discovery')).toBeVisible();
  await expect(page.getByText('Not run', { exact: true })).toHaveCount(2);
  await expect(page.getByRole('heading', { name: 'Recent checks' })).toBeVisible();
  await page.reload();
  await expect(page.getByRole('status')).toContainText('partial');
  expect(bff.unknown).toEqual([]);
});
