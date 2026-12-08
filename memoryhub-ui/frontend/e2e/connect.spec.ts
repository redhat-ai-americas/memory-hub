import { expect, test } from '@playwright/test';
import { mockBff } from './fixtures';

test('Connect uses the deployment endpoints and the selected project', async ({ page }) => {
  const bff = await mockBff(page, 'user');
  await page.goto('/#/identities?view=connect');
  await expect(page.getByRole('region', { name: 'Supported hosts' })).toContainText('host check not run');
  await expect(page.getByRole('heading', { name: 'What gets remembered' })).toBeVisible();
  await expect(page.getByText('https://mcp.memory.test/mcp/').first()).toBeVisible();
  await page.getByLabel('Project').selectOption('atlas-planner');
  await page.getByLabel('Host format').selectOption('agents-md');
  await expect(page.locator('pre')).toContainText('memoryhub config init --format agents-md --project atlas-planner');
  expect(bff.unknown).toEqual([]);
});

test('Connect renders the formats declared by the backend', async ({ page }) => {
  const bff = await mockBff(page, 'user', (key, payload) => key === 'GET /api/connect'
    ? { ...(payload as object), formats: [{ value: 'agents-md', label: 'AGENTS.md host', host_checks_available: false }] }
    : payload);
  await page.goto('/#/identities?view=connect');
  const formats = page.getByLabel('Host format');
  await expect(formats.locator('option')).toHaveCount(1);
  await expect(page.locator('pre')).toContainText('memoryhub config init --format agents-md');
  await expect(page.getByRole('region', { name: 'Supported hosts' })).not.toContainText('Claude Code');
  expect(bff.unknown).toEqual([]);
});

test('Connection check shows honest partial results and history', async ({ page }) => {
  const bff = await mockBff(page, 'user');
  await page.goto('/#/identities?view=verify');
  await expect(page.getByText('No check has run yet', { exact: true })).toBeVisible();
  await page.getByRole('button', { name: 'Run check' }).click();
  await expect(page.getByRole('status')).toContainText('Partly checked');
  await expect(page.getByText('Host tool discovery').first()).toBeVisible();
  await expect(page.getByText('Not run', { exact: true })).toHaveCount(2);
  await expect(page.getByRole('heading', { name: 'History' })).toBeVisible();
  await expect(page.getByRole('region', { name: 'Next steps' })).toContainText('agent host');
  await page.reload();
  await expect(page.getByRole('status')).toContainText('Partly checked');
  expect(bff.unknown).toEqual([]);
});
