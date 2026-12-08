import { expect, test, type Page } from '@playwright/test';
import { createAuditMock, MEMORY } from './audit.fixtures';
import { mockBff, type MockedBff } from './fixtures';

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
const log = (page: Page) => page.getByRole('region', { name: 'Activity log' });
const rows = (page: Page) => log(page).locator('tbody tr');

test('My activity lists the person’s and their agents’ events, newest first, with who did what', async ({ page }) => {
  const mock = createAuditMock();
  const bff = await mockBff(page, 'user', undefined, [mock.fixture]);
  const errors = watch(page);
  await page.goto('/#/overview');
  await expect(page.getByRole('heading', { level: 1 })).toHaveText('Overview');
  // The design's Work group: My activity is the first item of it.
  const items = await menu(page);
  expect(items.indexOf('My activity')).toBeGreaterThan(items.indexOf('Overview'));
  await page.getByRole('navigation', { name: 'Primary' }).getByRole('link', { name: 'My activity' }).click();
  await expect(page.getByRole('heading', { level: 1 })).toHaveText('My activity');
  await expect(page.getByRole('tab', { name: 'Activity log' })).toHaveAttribute('aria-selected', 'true');

  // Default period: 7 days. The row 60 days old is not asked for.
  await expect(rows(page)).toHaveCount(25);
  expect(mock.queries[0].get('days')).toBe('7');
  const first = rows(page).first();
  await expect(first).toContainText('mchen-agent');
  await expect(first).toContainText('your agent');
  await expect(first).toContainText('Write');
  await expect(first.getByRole('link', { name: 'Gripper torque limit is 11.5 N·m' })).toHaveAttribute('href', `#/memory/${MEMORY}`);
  await expect(log(page).locator('tr[data-event="138"]')).toContainText('on your request or memory');
  await expect(log(page).locator('tr[data-event="136"]')).toContainText('you · dashboard');
  await expect(log(page).locator('tr[data-event="139"]')).toContainText('Denied · never-store preference');
  const actors = page.getByRole('heading', { name: /By actor/ }).locator('..');
  await expect(actors).toContainText('mchen-agent');
  await expect(actors).toContainText('33');

  // Blocked writes name the rule that stopped each one.
  await expect(page.locator('[data-blocked="139"]')).toContainText('never-store preference');
  await expect(page.locator('[data-blocked="135"]')).toContainText('secrets scan');

  // Paging asks the server for page 2.
  await page.getByRole('button', { name: /next/i }).click();
  await expect(rows(page)).toHaveCount(11);
  await expect(actors).toContainText('33'); // Counts cover the filtered period, not this page.
  expect(mock.queries.at(-1)?.get('page')).toBe('2');
  expectClean(bff, errors);
});

test('filters go to the server: period, a domain or one event type from the catalogue, and the decision', async ({ page }) => {
  const mock = createAuditMock();
  const bff = await mockBff(page, 'user', undefined, [mock.fixture]);
  const errors = watch(page);
  await page.goto('/#/audit');
  await expect(rows(page)).toHaveCount(25);

  await page.getByLabel('Event type').selectOption('domain:request');
  await expect(rows(page)).toHaveCount(1);
  expect(mock.queries.at(-1)?.getAll('event_type')).toEqual(['request.created', 'request.decided']);
  await expect(page).toHaveURL(/type=domain%3Arequest/);

  await page.getByLabel('Event type').selectOption('memory.write');
  await page.getByLabel('Decision').selectOption('denied');
  await expect(rows(page)).toHaveCount(2);
  expect(mock.queries.at(-1)?.getAll('event_type')).toEqual(['memory.write']);
  expect(mock.queries.at(-1)?.get('decision')).toBe('denied');

  await page.getByLabel('Period').selectOption('1');
  await expect(rows(page)).toHaveCount(1);
  expect(mock.queries.at(-1)?.get('days')).toBe('1');

  // The filters survive a reload: they live in the URL.
  await page.reload();
  await expect(page.getByLabel('Decision')).toHaveValue('denied');
  await expect(page.getByLabel('Event type')).toHaveValue('memory.write');
  await expect(rows(page)).toHaveCount(1);
  expectClean(bff, errors);
});

test('an event opens with all its fields; the period says when the tenant keeps less', async ({ page }) => {
  const mock = createAuditMock({ retentionDays: 30 });
  const bff = await mockBff(page, 'user', undefined, [mock.fixture]);
  const errors = watch(page);
  await page.goto('/#/audit?days=90');
  await expect(page.getByText('Your tenant keeps personal activity for 30 days')).toBeVisible();
  await log(page).locator('tr[data-event="139"]').getByRole('button', { name: 'Write' }).click();
  const detail = page.getByTestId('event-detail');
  await expect(detail).toContainText('memory.write · #139');
  await expect(detail).toContainText('rule');
  await expect(detail).toContainText('never_store');
  await page.keyboard.press('Escape');
  await expect(detail).toHaveCount(0);
  expectClean(bff, errors);
});

test('Who read my memories shows readers and reads, never their content when hidden', async ({ page }) => {
  const bff = await mockBff(page, 'user');
  const errors = watch(page);
  await page.goto('/#/audit');
  await page.getByRole('tab', { name: 'Who read my memories' }).click();
  await expect(page).toHaveURL(/view=reads/);
  await expect(page.locator('[data-reader="jlee-agent"]')).toContainText('1 denied');
  await expect(page.locator('[data-reader="dosei"]')).toContainText('dashboard');
  await expect(page.getByText('Memory not available')).toBeVisible();
  await expect(page.getByText('mchen, mchen-agent')).toBeVisible();
  const all = page.waitForRequest((r) => r.url().includes('/api/me/reads') && r.url().includes('who=all'));
  await page.getByLabel('Include my agents').check();
  await expect(page).toHaveURL(/who=all/);
  await all;
  // The old /reads link opens this view.
  await page.goto('/#/reads');
  await expect(page.getByRole('tab', { name: 'Who read my memories' })).toHaveAttribute('aria-selected', 'true');
  expectClean(bff, errors);
});

test('incident notices show only incident reads of the person’s memories', async ({ page }) => {
  const mock = createAuditMock({ incidentRead: true });
  const bff = await mockBff(page, 'user', undefined, [mock.fixture]);
  const errors = watch(page);
  await page.goto('/#/audit?view=incidents');
  const notices = page.getByRole('region', { name: 'Incident notices' });
  await expect(notices).toContainText('dosei opened');
  await expect(notices.getByRole('link')).toHaveAttribute('href', `#/memory/${MEMORY}`);
  await expect(notices).not.toContainText('jlee-agent');
  expectClean(bff, errors);
});

test('admins have no My activity and never ask for one person’s events', async ({ page }) => {
  const bff = await mockBff(page, 'admin');
  const errors = watch(page);
  await page.goto('/#/overview');
  await expect(page.getByRole('heading', { level: 1 })).toContainText('Tenant overview');
  expect(await menu(page)).not.toContain('My activity');
  expect(bff.calls.filter((c) => /\/api\/(audit\?|audit$|me\/reads)/.test(c))).toEqual([]);
  expectClean(bff, errors);
});
