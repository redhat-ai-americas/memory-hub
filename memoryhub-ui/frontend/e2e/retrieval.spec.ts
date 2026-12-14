import { expect, test } from '@playwright/test';
import { mockBff } from './fixtures';
import { createRetrievalMock } from './retrieval.fixtures';

test('My activity shows the same private jobs and checks as retrieval operations', async ({ page }) => {
  const fixture = createRetrievalMock('user');
  const bff = await mockBff(page, 'user', undefined, [fixture]);
  await page.goto('/#/audit?view=jobs');
  await expect(page.getByRole('heading', { level: 1 })).toHaveText('My activity');
  await expect(page.getByRole('tab', { name: 'Background jobs' })).toHaveAttribute('aria-selected', 'true');
  await expect(page.getByRole('heading', { name: 'Background jobs' })).toBeVisible();
  await page.getByRole('tab', { name: 'Retrieval checks' }).click();
  await expect(page.getByText('Beacon ranking')).toBeVisible();
  expect(bff.unknown).toEqual([]);
});

test('a person runs a check, compares history and sees a missing expected memory', async ({ page }) => {
  const fixture = createRetrievalMock('user');
  const bff = await mockBff(page, 'user', undefined, [fixture]);
  await page.goto('/#/quality');
  await expect(page.getByRole('heading', { level: 1 })).toHaveText('Retrieval checks');
  await expect(page.getByText('Beacon ranking')).toBeVisible();
  await page.getByRole('button', { name: 'Run all checks' }).click();
  await expect(page.getByText('100%', { exact: true }).first()).toBeVisible();
  await page.getByRole('button', { name: 'Run all checks' }).click();
  await page.getByRole('tab', { name: 'Runs & compare' }).click();
  await expect(page.getByRole('heading', { name: 'Run history' })).toBeVisible();
  await page.getByLabel('Compare with').selectOption(fixture.state.runs[1].id);
  await expect(page.getByText('Outside the result limit')).toBeVisible();
  await page.getByRole('tab', { name: 'Background jobs' }).click();
  await expect(page.getByRole('region', { name: 'Daily job outcomes' })).toContainText('2 done');
  expect(bff.unknown).toEqual([]);
});

test('saved checks can be created, edited and deleted through the domain API', async ({ page }) => {
  const fixture = createRetrievalMock('user');
  const bff = await mockBff(page, 'user', undefined, [fixture]);
  await page.goto('/#/quality');
  await page.getByRole('button', { name: 'New check' }).click();
  await page.getByLabel('Check name').fill('Freshness check');
  await page.getByLabel('Search query').fill('calibration');
  await page.getByLabel('Expected memory IDs').fill('11111111-1111-4111-8111-111111111111');
  await page.getByRole('button', { name: 'Save check' }).click();
  await expect(page.getByText('Freshness check')).toBeVisible();
  const row = page.getByRole('row', { name: /Freshness check/ });
  await row.getByRole('button', { name: 'Edit' }).click();
  await page.getByLabel('Check name').fill('Updated check');
  await page.getByRole('button', { name: 'Save check' }).click();
  await expect(page.getByText('Updated check')).toBeVisible();
  await page.getByRole('row', { name: /Beacon ranking/ }).getByRole('button', { name: 'Edit' }).click();
  await page.getByLabel('Check name').fill('Beacon check updated');
  await page.getByRole('button', { name: 'Save check' }).click();
  expect(fixture.state.checks.find((item) => item.id === '22222222-2222-4222-8222-222222222222')?.request.mode).toBe('index');
  page.on('dialog', (dialog) => dialog.accept());
  await page.getByRole('row', { name: /Updated check/ }).getByRole('button', { name: 'Delete' }).click();
  await expect(page.getByText('Updated check')).toHaveCount(0);
  expect(bff.unknown).toEqual([]);
});

test('admin health labels its limited sample and operations never claim all users', async ({ page }) => {
  const fixture = createRetrievalMock('admin');
  const bff = await mockBff(page, 'admin', undefined, [fixture]);
  await page.goto('/#/quality?view=health');
  await expect(page.getByRole('heading', { level: 1 })).toHaveText('Retrieval health & operations');
  await expect(page.getByText(/Personal agents and other people are excluded/)).toBeVisible();
  await expect(page.getByText('Median latency')).toBeVisible();
  await page.getByRole('tab', { name: 'Background jobs' }).click();
  await expect(page.getByText(/Unbound services and your own jobs/)).toBeVisible();
  await expect(page.getByText('All users')).toHaveCount(0);
  expect(bff.unknown).toEqual([]);
});

test('admin retrieval uses the reference tabs and errors start filtered', async ({ page }) => {
  const fixture = createRetrievalMock('admin');
  fixture.state.jobs.push({ id: 'failed-admin-job', owner: 'service', kind: 'retrieval_checks', label: 'Retrieval checks', status: 'failed', trigger: 'manual', started_at: new Date().toISOString(), finished_at: new Date().toISOString(), duration_ms: 31, attempts: 1, correlation_id: '44444444-4444-4444-8444-444444444445', retry_of: null, error: 'RuntimeError', retryable: true, stale: false, detail: {} });
  const bff = await mockBff(page, 'admin', undefined, [fixture]);
  await page.goto('/#/quality');
  await expect(page.getByRole('tab', { name: 'Search runs' })).toHaveAttribute('aria-selected', 'true');
  for (const label of ['Org checks', 'Indexing & reranker', 'Search playground', 'Background jobs', 'Errors']) {
    await expect(page.getByRole('tab', { name: new RegExp(label) })).toBeVisible();
  }
  await page.getByRole('tab', { name: /Errors/ }).click();
  await expect(page.getByLabel('Job status')).toHaveValue('failed');
  await expect(page.getByText('RuntimeError')).toBeVisible();
  expect(bff.unknown).toEqual([]);
});

test('failed jobs show sanitized errors and can be filtered to one run', async ({ page }) => {
  const fixture = createRetrievalMock('user');
  const correlation = '44444444-4444-4444-8444-444444444444';
  fixture.state.jobs.push({ id: 'failed-job', owner: 'mchen', kind: 'retrieval_checks', label: 'Retrieval checks', status: 'failed', trigger: 'manual', started_at: new Date().toISOString(), finished_at: new Date().toISOString(), duration_ms: 31, attempts: 1, correlation_id: correlation, retry_of: null, error: 'RuntimeError', retryable: true, stale: false, detail: {} });
  const bff = await mockBff(page, 'user', undefined, [fixture]);
  await page.goto('/#/quality?view=jobs');
  await page.getByLabel('Job status').selectOption('failed');
  await expect(page.getByText('RuntimeError')).toBeVisible();
  await page.getByRole('button', { name: correlation.slice(0, 8) }).click();
  await expect(page.getByRole('button', { name: 'Clear run filter' })).toBeVisible();
  expect(fixture.state.called.some((call) => call.includes(`correlation_id=${correlation}`))).toBe(true);
  expect(bff.unknown).toEqual([]);
});
