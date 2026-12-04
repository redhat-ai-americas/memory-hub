import { expect, test } from '@playwright/test';
import { mockBff, type BffFixture } from './fixtures';

// Only Overview tests override these shared routes. Other page fixtures own
// their contracts when the full frontend is assembled.
const summaryFixture: BffFixture = {
  routes: [
    ['GET', /^\/api\/me\/requests$/], ['GET', /^\/api\/review$/], ['GET', /^\/api\/search\/health$/],
  ],
  respond: (_role, _method, path) => {
    if (path === '/api/me/requests') return { counts: { open: 2, decided: 1, withdrawn: 0 }, items: [] };
    if (path === '/api/review') return { counts: { promotion: 1, project_access: 2, contradiction: 1 }, items: [], total: 4 };
    return { runs: 3, avg: { tokens: 420 } };
  },
};

test('person sees the reference overview with only readable memory links', async ({ page }) => {
  const bff = await mockBff(page, 'user', undefined, [summaryFixture]);
  await page.goto('/#/overview');
  await expect(page.getByRole('heading', { level: 1 })).toHaveText('Overview');
  await expect(page.locator('.grid-kpi').getByRole('link', { name: /My agents/ })).toContainText('2');
  await expect(page.getByRole('link', { name: /Connect an agent/ })).toBeVisible();
  await expect(page.getByRole('region', { name: 'Operation trends' })).toContainText('Memory operations');
  await expect(page.getByRole('region', { name: 'Memory categories' })).toContainText('robotics');
  await expect(page.getByRole('region', { name: 'Recent activity' })).toContainText('my-agent');
  await expect(page.getByRole('region', { name: 'Recent activity' }).getByRole('link', { name: /11111111/ })).toHaveCount(1);
  await expect(page.getByRole('region', { name: 'My memories by scope' })).toContainText('Project');
  await expect(page.getByRole('region', { name: 'Getting started' })).toBeVisible();
  await expect(page.getByLabel('My open requests')).toContainText('2');
  await page.getByRole('region', { name: 'Getting started' }).getByRole('button', { name: 'Hide' }).click();
  await expect(page.getByRole('region', { name: 'Getting started' })).toHaveCount(0);
  expect(bff.calls).toContain('PATCH /api/me/prefs');
  expect(bff.unknown).toEqual([]);
});

test('admin sees the tenant layout with service-only activity and six ranges', async ({ page }) => {
  const bff = await mockBff(page, 'admin', undefined, [summaryFixture]);
  await page.goto('/#/overview');
  await expect(page.getByText('Searches · 24 h')).toBeVisible();
  await expect(page.getByRole('link', { name: /Manage users/ })).toBeVisible();
  await expect(page.getByRole('region', { name: 'Memories by scope' })).toContainText('Private');
  await expect(page.getByRole('region', { name: 'Memory categories' })).toContainText('robotics');
  await expect(page.getByRole('region', { name: 'Memory categories' })).toContainText('23%');
  await expect(page.getByRole('region', { name: 'Memory categories' })).toContainText('Showing the 8 most used of 10 categories.');
  await expect(page.getByRole('region', { name: 'Recent activity' })).toContainText('curator-service');
  await expect(page.getByRole('region', { name: 'Agent usage' })).toContainText('50%');
  await expect(page.getByRole('region', { name: 'Agent usage' })).toContainText('Personal agent activity is excluded');
  const health = page.getByRole('region', { name: 'Component health' });
  await expect(health).toContainText('Embedding');
  await expect(health).toContainText('Auth service');
  await expect(health).toContainText('Background jobs');
  await expect(health.locator('.hrow').nth(0)).toContainText('Healthy');
  await expect(health.locator('.hrow').nth(1)).toContainText('Unavailable');
  await expect(health.locator('.hrow').nth(2)).toContainText('Healthy');
  await expect(page.getByLabel('Quotas and governance')).toContainText('12 / 20');
  await expect(page.getByLabel('Context assembly')).toContainText('420');
  await page.getByRole('group', { name: 'Memory operation range' }).getByRole('button', { name: '1h' }).click();
  await page.getByRole('group', { name: 'Memory operation range' }).getByRole('button', { name: 'All time' }).click();
  expect(bff.calls).toContain('GET /api/overview');
  expect(bff.unknown).toEqual([]);
});
