import { expect, test, type Page } from '@playwright/test';
import { createAdminAuditMock, QUERY_1, SHARED } from './admin-audit.fixtures';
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
const timeline = (page: Page) => page.getByRole('region', { name: 'Audit timeline' });
const events = (page: Page) => timeline(page).locator('tbody tr[data-event]');

test('an admin reads the tenant log as a timeline and opens an event with every field', async ({ page }) => {
  const mock = createAdminAuditMock();
  const bff = await mockBff(page, 'admin', undefined, [mock.fixture]);
  const errors = watch(page);
  await page.goto('/#/overview');
  await expect(page.getByRole('heading', { level: 1 })).toContainText('Tenant overview');
  expect(await menu(page)).toContain('Audit & forensics');
  await page.getByRole('navigation', { name: 'Primary' }).getByRole('link', { name: 'Audit & forensics' }).click();
  await expect(page.getByRole('heading', { level: 1 })).toHaveText('Audit & forensics');
  await expect(page.getByText('People, their personal memories and their own agents never appear here').first()).toBeVisible();

  await expect(events(page)).toHaveCount(50);
  await expect(timeline(page).locator('tr.day-row').first()).toBeVisible();
  expect(mock.queries[0].get('days')).toBe('7');
  expect(mock.queries[0].get('sort')).toBe('newest');
  await expect(events(page).first()).toContainText('admin');
  await expect(events(page).first()).toContainText('Tenant settings changed');

  await timeline(page).locator('tr[data-event="1069"]').click();
  await expect(page).toHaveURL(/event=1069/);
  const detail = page.getByTestId('event-detail');
  await expect(detail).toContainText('memory.write · #1069');
  await expect(detail).toContainText('Denied · secrets scan');
  await expect(detail).toContainText('not shown'); // the owner is a person
  await expect(page.getByRole('link', { name: 'What did indexer know?' })).toBeVisible();
  expectClean(bff, errors);
});

test('filters, sorting and cursor paging go to the server', async ({ page }) => {
  const mock = createAdminAuditMock();
  const bff = await mockBff(page, 'admin', undefined, [mock.fixture]);
  const errors = watch(page);
  await page.goto('/#/audit');
  await expect(events(page)).toHaveCount(50);
  await expect(page.getByTestId('audit-count')).toHaveText('Page 1 · 70 events');

  await page.getByRole('button', { name: 'Next' }).click();
  await expect(events(page)).toHaveCount(20);
  await expect(page.getByTestId('audit-count')).toHaveText('Page 2 · 70 events');
  expect(mock.queries.at(-1)?.get('cursor')).toBeTruthy();
  await page.getByRole('button', { name: 'Previous' }).click();
  await expect(events(page)).toHaveCount(50);
  expect(mock.queries.at(-1)?.get('cursor')).toBe(null);

  await page.getByLabel('Actor').selectOption('indexer');
  await page.getByLabel('Scope').selectOption('organizational');
  await page.getByLabel('Event type').selectOption('memory.served');
  await expect(events(page)).toHaveCount(1);
  const q = mock.queries.at(-1)!;
  expect([q.get('actor'), q.get('scope'), q.getAll('event_type'), q.get('cursor')]).toEqual(['indexer', 'organizational', ['memory.served'], null]);

  await page.getByLabel('Event type').selectOption('');
  await page.getByLabel('Scope').selectOption('');
  await page.getByLabel('Order').selectOption('oldest');
  await expect(page).toHaveURL(/sort=oldest/);
  expect(mock.queries.at(-1)?.get('sort')).toBe('oldest');
  await expect(events(page).first()).not.toContainText('Session registered');
  expectClean(bff, errors);
});

test('Denied lists refusals only; events on one memory are one click away', async ({ page }) => {
  const mock = createAdminAuditMock();
  const bff = await mockBff(page, 'admin', undefined, [mock.fixture]);
  const errors = watch(page);
  await page.goto('/#/audit');
  await page.getByRole('tab', { name: 'Denied' }).click();
  await expect(page).toHaveURL(/view=denied/);
  await expect(events(page).first()).toBeVisible();
  expect(mock.queries.at(-1)?.get('decision')).toBe('denied');
  for (const row of await events(page).all()) await expect(row).toContainText('Denied');

  await page.getByRole('tab', { name: 'Audit log' }).click();
  await timeline(page).locator('tr[data-event="1067"]').click();
  await page.getByRole('button', { name: 'Events on this memory' }).click();
  await expect(page.getByText(`Events on memory ${SHARED}`)).toBeVisible();
  expect(mock.queries.at(-1)?.get('memory_id')).toBe(SHARED);
  await page.getByRole('button', { name: 'Show all memories' }).click();
  expect(mock.queries.at(-1)?.get('memory_id')).toBe(null);
  expectClean(bff, errors);
});

test('reference activity and retention tabs keep the admin audit boundary', async ({ page }) => {
  const mock = createAdminAuditMock();
  const bff = await mockBff(page, 'admin', undefined, [mock.fixture]);
  const errors = watch(page);
  await page.goto('/#/audit?view=activity');
  await expect(page.getByRole('tab', { name: 'Activity log' })).toHaveAttribute('aria-selected', 'true');
  await expect(timeline(page)).toBeVisible();
  expect(mock.queries.at(-1)?.get('actor')).toBe('dosei');
  await page.getByRole('tab', { name: 'Incident grants' }).click();
  await expect(page.getByText('An incident grant registry is not available')).toBeVisible();
  await page.getByRole('tab', { name: 'Retention' }).click();
  await expect(page.getByRole('link', { name: 'Open Tenant settings' })).toHaveAttribute('href', '#/settings');
  expect(bff.unknown).toEqual([]);
  expect(errors).toEqual([]);
});

test('forensics reconstructs what an agent was served by session and call, from the log or by hand', async ({ page }) => {
  const mock = createAdminAuditMock();
  const bff = await mockBff(page, 'admin', undefined, [mock.fixture]);
  const errors = watch(page);
  await page.goto('/#/audit');
  await timeline(page).locator('tr[data-event="1069"]').click();
  await page.getByRole('link', { name: 'What did indexer know?' }).click();
  await expect(page.getByRole('tab', { name: 'Forensics' })).toHaveAttribute('aria-selected', 'true');
  await expect(page.getByLabel('Agent or service')).toHaveValue('indexer');

  const calls = page.getByRole('region', { name: 'Search calls' });
  await expect(calls.locator(`[data-call="${QUERY_1}"]`)).toContainText('session s-1 · 2 served');
  await expect(calls.locator(`[data-call="${QUERY_1}"] li`)).toHaveText([/Atlas deploys on Fridays.*stub/, /Use the staging cluster for load tests.*full text/]);
  await expect(page.getByRole('region', { name: 'Reads' })).toContainText('Atlas deploys on Fridays');
  await expect(page.getByRole('region', { name: 'Other events' })).toContainText('Denied · secrets scan');
  const request = bff.calls.filter((c) => c.startsWith('GET /api/admin/audit/forensics'));
  expect(request.length).toBeGreaterThan(0);

  // A window can be chosen by hand.
  await page.getByLabel('Window').selectOption('24');
  await expect(page).toHaveURL(/hours=24/);
  await page.getByLabel('Agent or service').selectOption('ingest-bot');
  await expect(page.getByText('No service identity with that name')).toBeVisible();
  expectClean(bff, errors);
});

test('people never reach Audit & forensics or the admin audit API', async ({ page }) => {
  const bff = await mockBff(page, 'user');
  const errors = watch(page);
  await page.goto('/#/overview');
  await expect(page.getByRole('heading', { level: 1 })).toHaveText('Overview');
  expect(await menu(page)).not.toContain('Audit & forensics');
  // For a user, /audit is My activity.
  await page.goto('/#/audit');
  await expect(page.getByRole('heading', { level: 1 })).toHaveText('My activity');
  expect(bff.calls.filter((c) => c.includes('/api/admin/audit'))).toEqual([]);
  expectClean(bff, errors);
});
