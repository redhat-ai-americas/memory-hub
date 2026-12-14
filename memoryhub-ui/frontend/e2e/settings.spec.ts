import { expect, test, type Page } from '@playwright/test';
import { mockBff, type MockedBff } from './fixtures';
import { createSettingsMock } from './settings.fixtures';

const watch = (page: Page) => {
  const errors: string[] = [];
  page.on('pageerror', (e) => errors.push(e.stack || e.message));
  return errors;
};

const expectClean = (bff: MockedBff, errors: string[]) => {
  expect(bff.unknown, `calls to endpoints the BFF does not serve:\n${bff.unknown.join('\n')}`).toEqual([]);
  expect(errors, errors.join('\n')).toEqual([]);
};

const menu = async (page: Page) =>
  (await page.getByRole('navigation', { name: 'Primary' }).getByRole('link').allInnerTexts()).map((t) => t.replace(/\s*\d+$/, '').trim());
const save = (page: Page) => page.getByRole('button', { name: 'Save changes' }).first();
const section = (page: Page, name: string) => page.getByRole('region', { name, exact: true });

test('an admin opens Tenant settings from the menu; deployment values are locked and say so', async ({ page }) => {
  const bff = await mockBff(page, 'admin');
  const errors = watch(page);
  await page.goto('/#/overview');
  await expect(page.getByRole('heading', { level: 1 })).toContainText('Tenant overview');
  // The design's Tenant group is last.
  expect((await menu(page)).at(-1)).toBe('Tenant settings');
  await page.getByRole('navigation', { name: 'Primary' }).getByRole('link', { name: 'Tenant settings' }).click();
  await expect(page.getByRole('heading', { level: 1 })).toHaveText('Tenant settings');

  await expect(page.getByLabel('Tenant ID')).toHaveValue('lumen-eng');
  await expect(page.getByLabel('Tenant ID')).toBeDisabled();
  await expect(section(page, 'MCP endpoint')).toContainText('https://mcp.apps.example.test/mcp/');
  await expect(section(page, 'MCP endpoint')).toContainText('Set by the deployment');
  await expect(section(page, 'Models')).toContainText('http://embedding.models.svc:8080/embed');
  await expect(section(page, 'Models')).toContainText('Reranker');
  await expect(section(page, 'Models')).toContainText('Not configured');
  const governance = section(page, 'Isolation & governance');
  await expect(governance.locator('.set-check.dis', { hasText: 'Project isolation' })).toContainText('Set by the deployment');
  await expect(governance.locator('.set-check.dis', { hasText: 'Admins read personal memory' })).toContainText('Never · platform rule');
  await expect(page.getByText('Built-in defaults: nothing saved for this tenant yet')).toBeVisible();
  await expect(save(page)).toBeDisabled();
  expectClean(bff, errors);
});

test('settings no component reads yet are marked, and applied ones are not', async ({ page }) => {
  const bff = await mockBff(page, 'admin');
  const errors = watch(page);
  await page.goto('/#/settings');
  const pending = (label: string) => page.locator('.set-f, .set-check').filter({ hasText: label }).getByText('Not applied yet');
  for (const label of ['Cross-encoder reranking', 'Enterprise approvers required', 'Read operation detail', 'Revoke stale after']) {
    await expect(pending(label), label).toHaveCount(1);
    await expect(page.locator('.set-f, .set-check').filter({ hasText: label }).locator('input, select').first(), label).toBeDisabled();
  }
  for (const label of ['Max results', 'Contradiction revision threshold', 'Auto-quarantine threshold', 'Activity window', 'Key lifetime · max', 'Notify owners of review reads', 'Compaction mode', 'Dreaming schedule', 'Review after · days', 'Review above · records']) {
    await expect(pending(label), label).toHaveCount(0);
  }
  expectClean(bff, errors);
});

test('a save sends only the changed values and shows who saved', async ({ page }) => {
  const mock = createSettingsMock('admin');
  const bff = await mockBff(page, 'admin', undefined, [mock.fixture]);
  const errors = watch(page);
  await page.goto('/#/settings');
  await page.getByLabel('Display name').fill('Lumen Robotics');
  await page.getByLabel('Default time zone').selectOption('Europe/Dublin');
  await page.getByLabel('Max results').fill('25');
  await page.getByLabel('Notify owners of review reads').uncheck();
  await page.getByLabel(/Default weight/).fill('30');
  await page.getByLabel('What agents remember').selectOption('conservative');
  await page.getByLabel('Conversations kept · days').fill('30');
  await page.getByLabel('Tenant memory quota').fill('50000');
  await page.getByLabel('Allowed connection methods').selectOption('oauth');
  await expect(page.getByRole('status').filter({ hasText: 'You have unsaved changes.' })).toBeVisible();
  await save(page).click();

  await expect(page.getByText('Settings saved. The audit log records each old and new value.')).toBeVisible();
  await expect(page.getByText(/Last saved .* by dosei/)).toBeVisible();
  await expect(save(page)).toBeDisabled();
  expect(mock.patches).toEqual([
    {
      organization: { name: 'Lumen Robotics', time_zone: 'Europe/Dublin' },
      user_defaults: { write: { default_weight: 0.3 }, behavior_template: 'conservative' },
      retrieval: { max_results: 25 },
      governance: { notify_review_reads: false },
      audit: { retention: { conversation_days: 30 } },
      quotas: { tenant_memory_quota: 50000, connection_methods: 'oauth' },
    },
  ]);

  // Clearing a quota sends null: no limit.
  await page.getByLabel('Tenant memory quota').fill('');
  await save(page).click();
  await expect(page.getByLabel('Tenant memory quota')).toHaveValue('');
  expect(mock.patches[1]).toEqual({ quotas: { tenant_memory_quota: null } });
  expectClean(bff, errors);
});

test('a refused change keeps the edits and says why; Discard restores the saved values', async ({ page }) => {
  const mock = createSettingsMock('admin', { saved: true });
  const bff = await mockBff(page, 'admin', undefined, [mock.fixture]);
  const errors = watch(page);
  await page.goto('/#/settings');
  await expect(page.getByLabel('Display name')).toHaveValue('Lumen Robotics');
  await page.getByLabel('Longest key lifetime · days').fill('30');
  await save(page).click();
  await expect(page.getByText('quotas.key_lifetime_days must be an integer from 1 to 30')).toBeVisible();
  await expect(page.getByLabel('Longest key lifetime · days')).toHaveValue('30');
  expect(mock.patches).toEqual([]);

  await page.getByLabel('Contact email').fill('not-an-email');
  await page.getByRole('status').filter({ hasText: 'You have unsaved changes.' }).getByRole('button', { name: 'Discard' }).click();
  await expect(page.getByLabel('Longest key lifetime · days')).toHaveValue('365');
  await expect(page.getByLabel('Contact email')).toHaveValue('');
  await expect(save(page)).toBeDisabled();
  expectClean(bff, errors);
});

test('the section tabs jump to their card', async ({ page }) => {
  const bff = await mockBff(page, 'admin');
  const errors = watch(page);
  await page.goto('/#/settings');
  const tabs = page.getByRole('tablist', { name: 'Settings sections' });
  await tabs.getByRole('tab', { name: 'Quotas & client policy' }).click();
  await expect(section(page, 'Quotas & client policy')).toBeInViewport();
  await expect(tabs.getByRole('tab', { name: 'Quotas & client policy' })).toHaveAttribute('aria-selected', 'true');
  expectClean(bff, errors);
});

test('people never reach tenant settings', async ({ page }) => {
  const bff = await mockBff(page, 'user');
  const errors = watch(page);
  await page.goto('/#/overview');
  await expect(page.getByRole('heading', { level: 1 })).toContainText('Overview');
  expect(await menu(page)).not.toContain('Tenant settings');
  await page.goto('/#/settings');
  await expect(page.getByText('Only platform admins can open this')).toBeVisible();
  expect(bff.calls.filter((c) => c.includes('/api/admin/settings'))).toEqual([]);
  expectClean(bff, errors);
});
