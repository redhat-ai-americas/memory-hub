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

test('person sees only own activity and can dismiss getting started', async ({ page }) => {
  const bff = await mockBff(page, 'user', undefined, [summaryFixture]);
  await page.goto('/#/overview');
  await expect(page.getByRole('heading', { level: 1 })).toHaveText('Overview');
  await expect(page.getByText('Your agents’ searches · 24 hours')).toBeVisible();
  await expect(page.getByRole('region', { name: 'Operation trends' })).toContainText('Memory operations');
  await expect(page.getByRole('region', { name: 'Memory categories' })).toContainText('robotics');
  await expect(page.getByRole('region', { name: 'Getting started' })).toBeVisible();
  await expect(page.getByLabel('My open requests')).toContainText('2');
  await page.getByRole('region', { name: 'Getting started' }).getByRole('button', { name: 'Dismiss' }).click();
  await expect(page.getByRole('region', { name: 'Getting started' })).toHaveCount(0);
  expect(bff.calls).toContain('PATCH /api/me/prefs');
  expect(bff.unknown).toEqual([]);
});

test('admin sees service-only trend and component health without agent-use figures', async ({ page }) => {
  const bff = await mockBff(page, 'admin', undefined, [summaryFixture]);
  await page.goto('/#/overview');
  await expect(page.getByText('Service searches · 24 hours')).toBeVisible();
  await expect(page.getByText('Agent use of your memories')).toHaveCount(0);
  const health = page.getByRole('region', { name: 'Component health' });
  await expect(health).toContainText('Embedding');
  await expect(health).toContainText('Auth service');
  await expect(health).toContainText('Background jobs');
  await expect(health.locator('dd').nth(0)).toHaveText('Healthy');
  await expect(health.locator('dd').nth(1)).toHaveText('Unavailable');
  await expect(health.locator('dd').nth(2)).toHaveText('Healthy');
  await expect(page.getByLabel('Pending approvals')).toContainText('4');
  await expect(page.getByLabel('Governance usage')).toContainText('12 / 20');
  await expect(page.getByLabel('Governance usage')).toContainText('420 tokens per search');
  await page.getByRole('group', { name: 'Activity range' }).getByRole('button', { name: '30d' }).click();
  expect(bff.calls).toContain('GET /api/overview');
  expect(bff.unknown).toEqual([]);
});
