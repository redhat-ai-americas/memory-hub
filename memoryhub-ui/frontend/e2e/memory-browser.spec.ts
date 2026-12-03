import { expect, test, type Page } from '@playwright/test';
import { mockBff, type MockedBff } from './fixtures';
import { GONE, HELD, LIVE, memoryBrowser } from './memories.fixtures';

const watch = (page: Page) => {
  const errors: string[] = [];
  page.on('pageerror', (e) => errors.push(e.stack || e.message));
  return errors;
};
const expectClean = (bff: MockedBff, errors: string[]) => {
  expect(bff.unknown, `calls to endpoints the BFF does not serve:\n${bff.unknown.join('\n')}`).toEqual([]);
  expect(errors, errors.join('\n')).toEqual([]);
};
const row = (page: Page, text: string | RegExp) => page.locator('tbody tr').filter({ hasText: text });
const rowMenu = async (page: Page, text: string | RegExp) => {
  await row(page, text).getByRole('button', { name: 'Actions' }).click();
  return page.locator('tbody tr').filter({ hasText: text });
};

test('panning the graph keeps its view when pointer release is batched with movement', async ({ page }) => {
  const mock = memoryBrowser('user');
  const bff = await mockBff(page, 'user', undefined, [mock]);
  const errors = watch(page);
  await page.goto('/#/memories?view=graph');
  const graph = page.getByRole('img', { name: /Memory graph/ });
  await expect(graph).toBeVisible();
  const before = await graph.getAttribute('viewBox');
  await graph.evaluate((svg) => {
    for (const [type, x, y] of [
      ['pointerdown', 120, 120],
      ['pointermove', 150, 135],
      ['pointerup', 150, 135],
    ] as const) {
      svg.dispatchEvent(new PointerEvent(type, { bubbles: true, clientX: x, clientY: y }));
    }
  });
  await expect(graph).not.toHaveAttribute('viewBox', before!);
  expectClean(bff, errors);
});

test('semantic browse sends a relevance-ranked request without changing the text mode default', async ({ page }) => {
  const mock = memoryBrowser('user');
  const bff = await mockBff(page, 'user', undefined, [mock]);
  const errors = watch(page);
  await page.goto('/#/memories?q=gripper');
  await expect(row(page, 'Gripper torque limit')).toBeVisible();
  expect(mock.calls.find((call) => call.startsWith('GET /api/memories/browse'))).toContain('mode=text');
  await page.getByRole('button', { name: 'Search mode' }).click();
  await page.getByRole('menuitemradio', { name: 'Semantic' }).click();
  await expect(page).toHaveURL(/mode=semantic/);
  await expect(page.getByRole('button', { name: 'Sort' })).toContainText('Relevance');
  expect(mock.calls.filter((call) => call.startsWith('GET /api/memories/browse')).at(-1)).toMatch(/mode=semantic.*sort=relevance/);
  expectClean(bff, errors);
});

test('a person can save, restore, rename and delete a private browser selection', async ({ page }) => {
  const mock = memoryBrowser('user');
  const bff = await mockBff(page, 'user', undefined, [mock]);
  const errors = watch(page);
  await page.goto('/#/memories?scope=project&q=gripper');
  await page.getByRole('button', { name: 'Saved queries' }).click();
  await page.getByLabel('Save current filters').fill('Atlas notes');
  await page.getByRole('button', { name: 'Save query' }).click();
  await expect(page.getByRole('button', { name: 'Atlas notes' })).toBeVisible();
  expect(mock.saved[0].filters).toMatchObject({ q: 'gripper', scope: ['project'] });
  await page.getByRole('button', { name: 'Rename' }).click();
  await page.getByLabel('New query name').fill('Atlas robotics');
  await page.getByRole('button', { name: 'Save name' }).click();
  await expect(page.getByRole('button', { name: 'Atlas robotics' })).toBeVisible();
  await page.getByRole('button', { name: 'Atlas robotics' }).click();
  await expect(page).toHaveURL(/scope=project/);
  await expect(page).toHaveURL(/q=gripper/);
  await page.getByRole('button', { name: 'Saved queries' }).click();
  page.once('dialog', (dialog) => void dialog.accept());
  await page.getByRole('button', { name: 'Delete' }).click();
  await expect(page.getByText('No saved queries yet.')).toBeVisible();
  expectClean(bff, errors);
});

test('a visible near-duplicate score appears on its memory row', async ({ page }) => {
  const mock = memoryBrowser('user');
  mock.rows[0].near_duplicate = 0.96;
  const bff = await mockBff(page, 'user', undefined, [mock]);
  const errors = watch(page);
  await page.goto('/#/memories');
  await expect(row(page, 'Gripper torque limit')).toContainText('Near duplicate 96%');
  expectClean(bff, errors);
});

test('the timeline plots visible memories by scope and preserves the browser selection', async ({ page }) => {
  const mock = memoryBrowser('user');
  const bff = await mockBff(page, 'user', undefined, [mock]);
  const errors = watch(page);
  await page.goto('/#/memories?scope=project');
  await expect(row(page, 'Gripper torque limit')).toBeVisible();
  await page.getByRole('button', { name: 'Timeline' }).click();
  await expect(page).toHaveURL(/view=timeline/);
  await expect(page.getByRole('region', { name: 'Memory timeline' })).toBeVisible();
  await expect(page.getByRole('img', { name: 'Timeline of 1 memories' })).toBeVisible();
  // The points endpoint uses the table's Core filters, not paging or sorting.
  const timeline = mock.calls.find((c) => c.startsWith('GET /api/memories/timeline/points'))!;
  expect(timeline).toContain('scope=project');
  expect(timeline).toContain('days=0');
  expect(timeline).toContain('field=created');
  expect(timeline).not.toMatch(/page=|per_page=|sort=/);
  // The table's tab and the filters carried over stay visible.
  await expect(page.getByRole('tab', { name: /Current/ })).toBeVisible();
  await expect(page.getByText('Scope: Project')).toBeVisible();

  await page.getByRole('button', { name: 'Remove Scope: Project' }).click();
  await page.getByRole('button', { name: /Project memory: Gripper torque limit/ }).click();
  await expect(page.getByRole('complementary', { name: 'Selected memory' })).toContainText('Gripper torque limit');
  await expect(page).toHaveURL(/sel=11111111/);
  await page.getByRole('button', { name: 'Table' }).click();
  await expect(page).toHaveURL(/sel=11111111/);
  await page.getByRole('button', { name: 'Timeline' }).click();
  await page.getByRole('button', { name: '7 days' }).click();
  await expect(page).toHaveURL(/tdays=7/);
  await page.getByRole('group', { name: 'Place memories by' }).getByRole('button', { name: 'Last changed' }).click();
  await expect(page).toHaveURL(/tby=updated/);
  expect(mock.calls.some((c) => c.includes('/api/memories/timeline/points') && c.includes('field=updated'))).toBe(true);
  expectClean(bff, errors);
});

test('a person is offered only what the capabilities allow', async ({ page }) => {
  const mock = memoryBrowser('user');
  const bff = await mockBff(page, 'user', undefined, [mock]);
  const errors = watch(page);
  await page.goto('/#/memories');
  await expect(row(page, 'Gripper torque limit')).toBeVisible();
  // People never see the moderation tabs or actions.
  await expect(page.getByRole('tab', { name: /Quarantined/ })).toHaveCount(0);
  const live = await rowMenu(page, 'Gripper torque limit');
  await expect(page.getByRole('button', { name: 'Delete', exact: true })).toBeVisible();
  await expect(page.getByRole('button', { name: 'Quarantine' })).toHaveCount(0);
  await expect(live).toBeVisible();
  await page.keyboard.press('Escape');
  await rowMenu(page, 'Organization travel policy');
  await expect(page.getByRole('button', { name: 'Delete', exact: true })).toHaveCount(0);
  await page.keyboard.press('Escape');

  await row(page, 'Gripper torque limit').getByRole('checkbox').check();
  await row(page, 'Organization travel policy').getByRole('checkbox').check();
  await expect(page.getByRole('button', { name: 'Delete', exact: true })).toBeDisabled();
  await expect(page.getByRole('button', { name: 'Add relationship' })).toBeDisabled();
  expect(mock.calls.some((c) => c.startsWith('POST'))).toBe(false);
  expectClean(bff, errors);
});

test('a moderator quarantines and releases through the capabilities', async ({ page }) => {
  const mock = memoryBrowser('admin');
  const bff = await mockBff(page, 'admin', undefined, [mock]);
  const errors = watch(page);
  await page.goto('/#/memories');
  await expect(row(page, 'Gripper torque limit')).toBeVisible();

  // Not moderated: no quarantine on the row, and the selection cannot be quarantined.
  await rowMenu(page, 'Organization travel policy');
  await expect(page.getByRole('button', { name: 'Quarantine' })).toHaveCount(0);
  await page.keyboard.press('Escape');
  await row(page, 'Organization travel policy').getByRole('checkbox').check();
  await expect(page.getByRole('button', { name: 'Quarantine', exact: true })).toBeDisabled();
  await row(page, 'Organization travel policy').getByRole('checkbox').uncheck();

  await rowMenu(page, 'Gripper torque limit');
  await page.getByRole('button', { name: 'Quarantine', exact: true }).click();
  const dialog = page.getByRole('dialog');
  await dialog.getByLabel('Reason').fill('Contains a contract number');
  await dialog.getByRole('button', { name: 'Quarantine', exact: true }).click();
  await expect(page.getByText('1 memory quarantined — agents stop receiving it.')).toBeVisible();
  await expect(row(page, 'Gripper torque limit')).toHaveCount(0);
  expect(mock.calls).toContain('POST /api/memories/bulk');

  await page.getByRole('tab', { name: /Quarantined/ }).click();
  await expect(row(page, 'Gripper torque limit')).toContainText('quarantined');
  await row(page, 'Gripper torque limit').getByRole('checkbox').check();
  await row(page, 'Customer contract number').getByRole('checkbox').check();
  await page.getByRole('button', { name: 'Release', exact: true }).click();
  await page.getByRole('dialog').getByRole('button', { name: 'Release', exact: true }).click();
  await expect(page.getByText('2 memories released — agents get them again.')).toBeVisible();
  await expect(page.getByText('Nothing quarantined')).toBeVisible();
  expect(mock.rows.find((r) => r.id === HELD)!.lifecycle).toBe('active');
  expect(mock.rows.find((r) => r.id === LIVE)!.lifecycle).toBe('active');
  expectClean(bff, errors);
});

test('a moderator asks a second moderator to remove a deleted memory for good', async ({ page }) => {
  const mock = memoryBrowser('admin');
  const bff = await mockBff(page, 'admin', undefined, [mock]);
  const errors = watch(page);
  await page.goto('/#/memories?tab=deleted');
  const gone = row(page, /Content hidden/);
  await expect(gone).toContainText('deleted');
  // A deleted memory is not quarantined, released or deleted again.
  await expect(page.getByRole('button', { name: 'Quarantine', exact: true })).toHaveCount(0);
  await rowMenu(page, /Content hidden/);
  await expect(page.getByRole('button', { name: 'Delete', exact: true })).toHaveCount(0);
  await page.getByRole('button', { name: 'Ask to remove for good…' }).click();
  const dialog = page.getByRole('dialog');
  await expect(dialog).toContainText('A second moderator decides in the review queue');
  await expect(dialog.getByRole('button', { name: 'Send request' })).toBeDisabled();
  await dialog.getByLabel('Reason (required)').fill('Leaked credential');
  await dialog.getByRole('button', { name: 'Send request' }).click();
  await expect(page.getByText('Request sent — a second moderator decides in the review queue.')).toBeVisible();
  await expect(gone).toContainText('You asked to remove it for good');
  await rowMenu(page, /Content hidden/);
  await expect(page.getByRole('button', { name: 'Ask to remove for good…' })).toHaveCount(0);
  await page.keyboard.press('Escape');
  expect(mock.calls).toContain(`POST /api/memory/${GONE}/hard-delete-request`);
  expectClean(bff, errors);
});

test('an open request elsewhere is reported, not shown as a raw error', async ({ page }) => {
  const mock = memoryBrowser('admin');
  mock.conflictNext = true;
  const bff = await mockBff(page, 'admin', undefined, [mock]);
  const errors = watch(page);
  await page.goto('/#/memories?tab=deleted');
  await rowMenu(page, /Content hidden/);
  await page.getByRole('button', { name: 'Ask to remove for good…' }).click();
  const dialog = page.getByRole('dialog');
  await dialog.getByLabel('Reason (required)').fill('Leaked credential');
  await dialog.getByRole('button', { name: 'Send request' }).click();
  await expect(dialog).toContainText('A request to remove this memory for good is already open.');
  await expect(dialog).not.toContainText('request_id');
  expectClean(bff, errors);
});
