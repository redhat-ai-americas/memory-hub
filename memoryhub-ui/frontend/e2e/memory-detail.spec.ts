import { expect, test, type Page } from '@playwright/test';
import { mockBff, type MockedBff } from './fixtures';
import { ENTITY, memoryPage, PAGE_ID } from './memories.fixtures';

const watch = (page: Page) => {
  const errors: string[] = [];
  page.on('pageerror', (e) => errors.push(e.stack || e.message));
  return errors;
};
const expectClean = (bff: MockedBff, errors: string[]) => {
  expect(bff.unknown, `calls to endpoints the BFF does not serve:\n${bff.unknown.join('\n')}`).toEqual([]);
  expect(errors, errors.join('\n')).toEqual([]);
};

test('a person reads every version with its weight and writer, and the entities it mentions', async ({ page }) => {
  const mock = memoryPage('user', 'live');
  const bff = await mockBff(page, 'user', undefined, [mock]);
  const errors = watch(page);
  await page.goto(`/#/memory/${PAGE_ID}`);
  await expect(page.getByRole('heading', { level: 1 })).toContainText('Torque limit revision 120');
  const history = page.locator('section').filter({ has: page.getByRole('heading', { name: 'Version history' }) });
  await expect(history.locator('.vrow')).toHaveCount(100);
  await expect(history.locator('.vrow').first()).toContainText('current · mchen (you) · weight 0.90');
  await expect(history.locator('.vrow').nth(1)).toContainText('superseded · claude-code-mchen · weight 0.60');
  await history.getByRole('button', { name: 'Load older versions (20 more)' }).click();
  await expect(history.locator('.vrow')).toHaveCount(120);
  await expect(history.getByRole('button', { name: /Load older versions/ })).toHaveCount(0);
  expect(mock.calls).toContain(`GET /api/memory/${PAGE_ID}/versions?offset=100&limit=100`);
  await expect(page.getByRole('tab', { name: /Versions/ })).toContainText('120');
  await expect(page.getByRole('link', { name: 'Atlas arm' })).toHaveAttribute('href', `#/entity/${ENTITY}`);
  await page.getByRole('tab', { name: 'Branches' }).click();
  await expect(page).toHaveURL(/tab=branches/);
  await expect(page.getByRole('heading', { name: 'Branches' }).first()).toBeVisible();
  await page.getByRole('tab', { name: 'Relationships' }).click();
  await expect(page).toHaveURL(/tab=relationships/);
  await expect(page.getByRole('heading', { name: 'Relationships' }).first()).toBeVisible();
  // People never get moderation actions.
  for (const name of ['Quarantine', 'Release from quarantine', 'Ask to remove for good…', 'Ask to restore']) {
    await expect(page.getByRole('button', { name, exact: true })).toHaveCount(0);
  }
  expectClean(bff, errors);
});

test('memory detail keeps access in its tab and agent usage in the side panel', async ({ page }) => {
  const mock = memoryPage('user', 'live');
  const bff = await mockBff(page, 'user', undefined, [mock]);
  const errors = watch(page);
  await page.goto(`/#/memory/${PAGE_ID}`);
  await expect(page.getByRole('tab', { name: 'Versions' })).toBeVisible();
  await expect(page.getByRole('tab', { name: 'Branches' })).toBeVisible();
  await expect(page.getByRole('tab', { name: 'Relationships' })).toBeVisible();
  await expect(page.getByRole('tab', { name: 'Usage' })).toHaveCount(0);
  await expect(page.getByRole('tab', { name: 'Source' })).toHaveCount(0);
  await expect(page.getByRole('tab', { name: /Similar/ })).toHaveCount(0);
  await expect(page.getByRole('heading', { name: 'Agent usage · 30 d' })).toBeVisible();
  await expect(page.getByText('Served in search')).toBeVisible();
  await expect(page.getByText('3 (60%)')).toBeVisible();
  await expect(page.getByRole('columnheader', { name: 'Purpose' })).toBeVisible();
  await expect(page.getByText('claude-code-mchen · for mchen')).toBeVisible();
  await page.getByRole('tab', { name: 'Access log' }).click();
  await expect(page.getByRole('heading', { name: 'Access log' })).toBeVisible();
  await expect(page.getByRole('heading', { name: 'Agent usage · 30 d' })).toBeVisible();
  await expect(page.getByText('read_memory')).toBeVisible();
  expect(mock.calls).toContain(`GET /api/memory/${PAGE_ID}/access-log?page=1&days=30`);
  expect(mock.calls).toContain(`GET /api/memory/${PAGE_ID}/usage?days=30`);
  expectClean(bff, errors);
});

test('an administrator cannot request individual access or usage activity', async ({ page }) => {
  const mock = memoryPage('admin', 'quarantined');
  const bff = await mockBff(page, 'admin', undefined, [mock]);
  const errors = watch(page);
  await page.goto(`/#/memory/${PAGE_ID}`);
  await expect(page.getByRole('tab', { name: 'Access log' })).toHaveCount(0);
  await expect(page.getByRole('tab', { name: 'Usage' })).toHaveCount(0);
  await expect(page.getByRole('tab', { name: 'Source' })).toHaveCount(0);
  await expect(page.getByRole('tab', { name: /Similar/ })).toHaveCount(0);
  expect(mock.calls.some((call) => call.includes('/access-log'))).toBe(false);
  expect(mock.calls.some((call) => call.includes('/usage'))).toBe(false);
  expectClean(bff, errors);
});

test('a person proposes a promotion to a project they belong to', async ({ page }) => {
  const mock = memoryPage('user', 'live');
  const bff = await mockBff(page, 'user', undefined, [mock]);
  const errors = watch(page);
  await page.goto(`/#/memory/${PAGE_ID}`);
  await page.getByRole('button', { name: 'Propose promotion' }).click();
  const dialog = page.getByRole('dialog');
  await expect(dialog.getByLabel('Share with')).toHaveValue('project');
  await expect(dialog.getByLabel('Project')).toHaveValue('atlas-planner');
  await dialog.getByLabel('Share with').selectOption('organizational');
  await expect(dialog.getByLabel('Project')).toHaveCount(0);
  await dialog.getByLabel('Why').fill('Every team uses this limit');
  await dialog.getByRole('button', { name: 'Send request' }).click();
  await expect(page.getByText('Promotion proposed — reviewers decide; follow it in My requests.')).toBeVisible();
  expect(mock.bodies['POST /api/me/requests']).toEqual({
    kind: 'promotion',
    memory_id: PAGE_ID,
    target_scope: 'organizational',
    reason: 'Every team uses this limit',
  });
  expectClean(bff, errors);
});

test('the author of a deleted memory sees it without its content and asks for it back', async ({ page }) => {
  const mock = memoryPage('user', 'removed');
  const bff = await mockBff(page, 'user', undefined, [mock]);
  const errors = watch(page);
  await page.goto(`/#/memory/${PAGE_ID}`);
  await expect(page.getByText('Content hidden while it is deleted.')).toBeVisible();
  await expect(page.getByText(/You wrote it, so you can ask a moderator to restore it/)).toBeVisible();
  await expect(page.getByText('Torque limit revision')).toHaveCount(0);
  for (const name of ['Edit · new version', 'Report contradiction', 'Propose promotion']) {
    await expect(page.getByRole('button', { name })).toHaveCount(0);
  }
  await page.getByRole('button', { name: 'Ask to restore' }).click();
  const dialog = page.getByRole('dialog');
  await expect(dialog).toContainText('it comes back with every version and branch deleted with it');
  await dialog.getByLabel('Why it should come back').fill('Deleted by mistake');
  await dialog.getByRole('button', { name: 'Send request' }).click();
  await expect(page.getByText('Request sent — a moderator decides; follow it in My requests.')).toBeVisible();
  expect(mock.bodies['POST /api/me/requests']).toEqual({ kind: 'restore', memory_id: PAGE_ID, reason: 'Deleted by mistake' });
  await expect(page.getByText('You asked to restore it')).toBeVisible();
  await expect(page.getByRole('button', { name: 'Ask to restore' })).toHaveCount(0);
  expectClean(bff, errors);
});

test('a moderator releases a quarantined memory and asks for its removal for good', async ({ page }) => {
  const mock = memoryPage('admin', 'quarantined');
  const bff = await mockBff(page, 'admin', undefined, [mock]);
  const errors = watch(page);
  await page.goto(`/#/memory/${PAGE_ID}`);
  await expect(page.getByText(/^Quarantined\./)).toBeVisible();
  await expect(page.getByRole('button', { name: 'Quarantine', exact: true })).toHaveCount(0);
  // Entity names stay, but entity pages are a user screen.
  await expect(page.getByText('Atlas arm')).toBeVisible();
  await expect(page.getByRole('link', { name: 'Atlas arm' })).toHaveCount(0);
  // No person's name reaches an Admin.
  await expect(page.locator('body')).not.toContainText('mchen');

  await page.getByRole('button', { name: 'Ask to remove for good…' }).click();
  await page.getByRole('dialog').getByLabel('Reason (required)').fill('Contains a contract number');
  await page.getByRole('dialog').getByRole('button', { name: 'Send request' }).click();
  await expect(page.getByText('You asked to remove it for good')).toBeVisible();
  await expect(page.getByRole('button', { name: 'Ask to remove for good…' })).toHaveCount(0);
  expect(mock.bodies[`POST /api/memory/${PAGE_ID}/hard-delete-request`]).toEqual({ reason: 'Contains a contract number' });

  await page.getByRole('button', { name: 'Release from quarantine' }).click();
  await page.getByRole('dialog').getByRole('button', { name: 'Release', exact: true }).click();
  await expect(page.getByText('1 memory released — agents get it again.')).toBeVisible();
  await expect(page.getByRole('button', { name: 'Quarantine', exact: true })).toBeVisible();
  await expect(page.getByText(/^Quarantined\./)).toHaveCount(0);
  expect(mock.bodies['POST /api/memories/bulk']).toEqual({ action: 'restore', ids: [PAGE_ID] });
  expectClean(bff, errors);
});
