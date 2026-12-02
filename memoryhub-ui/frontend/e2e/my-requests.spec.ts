import { expect, test, type Page } from '@playwright/test';
import { memoryId, mockBff, type MockedBff } from './fixtures';
import requestsFixture, { deletedMemoryId, requestIds } from './requests.fixtures';

const watch = (page: Page) => {
  const errors: string[] = [];
  page.on('pageerror', (e) => errors.push(e.stack || e.message));
  return errors;
};

const expectClean = (bff: MockedBff, errors: string[]) => {
  expect(bff.unknown, `calls to endpoints the BFF does not serve:\n${bff.unknown.join('\n')}`).toEqual([]);
  expect(errors, errors.join('\n')).toEqual([]);
};

const row = (page: Page, id: string) => page.locator(`tr[data-request="${id}"]`);
const tabs = (page: Page) => page.getByRole('tablist', { name: 'Request state' });

/** One more project the viewer is not a member of, so project access has something to ask for. */
const withJoinableProject = (key: string, payload: unknown) => {
  if (key !== 'GET /api/projects') return payload;
  const body = payload as { items: Record<string, unknown>[] };
  return { ...body, items: [...body.items, { ...body.items[0], name: 'nova-p', my_role: null, invite_only: false }] };
};

test('a named recipient proposes an invited personal memory to a project for Admin review', async ({ page }) => {
  const requests = requestsFixture('user', true);
  const bff = await mockBff(page, 'user', undefined, [requests]);
  const errors = watch(page);
  await page.goto('/#/review');
  const invitation = page.getByRole('region', { name: 'Invitations to propose publication' });
  await expect(invitation).toContainText('Path planner budget is 40 ms');
  await invitation.getByRole('button', { name: 'Propose to a project' }).click();
  const dialog = page.getByRole('dialog');
  await expect(dialog.getByLabel('What do you need?')).toHaveValue('promotion');
  await expect(dialog.getByLabel('What do you need?')).toBeDisabled();
  await expect(dialog.getByLabel('Target scope')).toHaveValue('project');
  await expect(dialog.getByLabel('Target scope')).toBeDisabled();
  await dialog.getByLabel('Project', { exact: true }).selectOption('atlas-planner');
  await dialog.getByRole('button', { name: 'Submit request' }).click();
  await expect(dialog).toHaveCount(0);
  expect(requests.log).toContain('submit promotion project atlas-planner');
  expectClean(bff, errors);
});

test('lists open, decided and withdrawn requests, filtered by state on the server and by type', async ({ page }) => {
  const bff = await mockBff(page, 'user');
  const errors = watch(page);
  await page.goto('/#/review');
  await expect(page.getByRole('heading', { level: 1 })).toHaveText('My requests');
  const menu = (await page.getByRole('navigation', { name: 'Primary' }).getByRole('link').allInnerTexts()).map((t) => t.replace(/\s*\d+$/, '').trim());
  // The design's Work group: My requests comes right before Projects.
  expect(menu.indexOf('My requests')).toBe(menu.indexOf('Projects') - 1);
  await expect(tabs(page).getByRole('tab', { name: /Open\s*2/ })).toBeVisible();
  await expect(tabs(page).getByRole('tab', { name: /Decided\s*2/ })).toBeVisible();
  await expect(tabs(page).getByRole('tab', { name: /Withdrawn\s*1/ })).toBeVisible();
  await expect(row(page, requestIds.openPromotion)).toContainText('Gripper torque limit is 11.5 N·m');
  await expect(row(page, requestIds.openPromotion)).toContainText('Personal');
  await expect(row(page, requestIds.openPromotion)).toContainText('Organizational');
  await expect(row(page, requestIds.openPromotion)).toContainText('Waiting for review');
  await expect(row(page, requestIds.openPromotion)).toContainText('Every arm team needs this limit');
  await expect(row(page, requestIds.openAccess)).toContainText('Waiting for a Platform Admin');
  await expect(row(page, requestIds.openAccess)).toContainText('Viewer');
  await expect(row(page, requestIds.approved)).toHaveCount(0);
  const recent = page.getByRole('region', { name: 'Recently decided' });
  await expect(recent).toContainText('Path planner budget is 40 ms');
  await expect(recent).toContainText('Old calibration notes');
  await expect(recent.getByRole('link', { name: 'Path planner budget is 40 ms' }))
    .toHaveAttribute('href', new RegExp(`tab=decided.*id=${requestIds.approved}`));

  const decided = page.waitForRequest((r) => r.url().endsWith('/api/me/requests?state=decided'));
  await tabs(page).getByRole('tab', { name: /Decided/ }).click();
  await decided;
  await expect(page).toHaveURL(/tab=decided/);
  await expect(row(page, requestIds.approved)).toContainText('Approved');
  await expect(row(page, requestIds.approved)).toContainText('Useful for the planner team');
  await expect(row(page, requestIds.approved)).toContainText('dosei');
  await expect(row(page, requestIds.rejected)).toContainText('Rejected');
  await expect(row(page, requestIds.rejected)).toContainText('Superseded by the 2026 calibration');

  await page.getByRole('group', { name: 'Request type' }).getByRole('button', { name: 'Restore' }).click();
  await expect(page).toHaveURL(/kind=restore/);
  await expect(page.locator('tr[data-request]')).toHaveCount(1);
  await expect(row(page, requestIds.rejected)).toBeVisible();
  await page.getByRole('group', { name: 'Request type' }).getByRole('button', { name: 'Project access' }).click();
  await expect(page.getByText('No requests of this type')).toBeVisible();

  await tabs(page).getByRole('tab', { name: /Withdrawn/ }).click();
  await page.getByRole('group', { name: 'Request type' }).getByRole('button', { name: 'All types' }).click();
  await expect(row(page, requestIds.withdrawn)).toContainText('Shared knowledge');
  expectClean(bff, errors);
});

test('promotes a memory to a project and points to an identical open request', async ({ page }) => {
  const requests = requestsFixture('user');
  const bff = await mockBff(page, 'user', undefined, [requests]);
  const errors = watch(page);
  await page.goto('/#/review');
  await page.getByRole('button', { name: 'New request' }).click();
  const dialog = page.getByRole('dialog');
  await expect(dialog.getByRole('button', { name: 'Submit request' })).toBeDisabled();
  await dialog.getByRole('button', { name: /Path planner budget is 40 ms/ }).click();
  await dialog.getByLabel('Target scope').selectOption('project');
  await expect(dialog.getByRole('button', { name: 'Submit request' })).toBeDisabled();
  await dialog.getByLabel('Project', { exact: true }).selectOption('atlas-planner');
  await dialog.getByLabel('Why (shown to the reviewer)').fill('The planner budget applies to every arm');
  const submitted = page.waitForRequest((r) => r.method() === 'POST' && r.url().endsWith('/api/me/requests'));
  await dialog.getByRole('button', { name: 'Submit request' }).click();
  expect((await submitted).postDataJSON()).toEqual({
    kind: 'promotion',
    memory_id: '22222222-2222-4222-8222-222222222222',
    target_scope: 'project',
    project: 'atlas-planner',
    reason: 'The planner budget applies to every arm',
  });
  await expect(page.getByRole('dialog')).toHaveCount(0);
  await expect(tabs(page).getByRole('tab', { name: /Open\s*3/ })).toBeVisible();
  await expect(page.locator('tr[data-request]').filter({ hasText: 'Path planner budget is 40 ms' })).toContainText('atlas-planner');

  // The same promotion again: the server answers 409 with the open request's id.
  await page.getByRole('button', { name: 'New request' }).click();
  await dialog.getByRole('button', { name: /Gripper torque limit/ }).click();
  await dialog.getByRole('button', { name: 'Submit request' }).click();
  await expect(dialog.getByRole('alert')).toContainText('An identical request is already open');
  await dialog.getByRole('button', { name: 'Open it' }).click();
  await expect(page).toHaveURL(new RegExp(`id=${requestIds.openPromotion}`));
  await expect(page.getByRole('dialog', { name: 'Request' })).toContainText('Every arm team needs this limit');
  expect(requests.log).toEqual(['submit promotion project atlas-planner']);
  expectClean(bff, errors);
});

test('asks to join a project as a viewer and asks for a deleted memory back', async ({ page }) => {
  const requests = requestsFixture('user');
  const bff = await mockBff(page, 'user', withJoinableProject, [requests]);
  const errors = watch(page);
  await page.goto('/#/review');
  await page.getByRole('button', { name: 'New request' }).click();
  const dialog = page.getByRole('dialog');
  await dialog.getByLabel('What do you need?').selectOption('project_access');
  await expect(dialog.getByLabel('Project', { exact: true }).locator('option')).toHaveText(['Choose a project', 'nova-p']);
  await dialog.getByLabel('Project', { exact: true }).selectOption('nova-p');
  await dialog.getByLabel('Role you ask for').selectOption('viewer');
  const access = page.waitForRequest((r) => r.method() === 'POST' && r.url().endsWith('/api/me/requests'));
  await dialog.getByRole('button', { name: 'Submit request' }).click();
  expect((await access).postDataJSON()).toEqual({ kind: 'project_access', project: 'nova-p', project_role: 'viewer' });
  await expect(page.locator('tr[data-request]').filter({ hasText: 'Join project nova-p' })).toContainText('Waiting for a Platform Admin');

  await page.getByRole('button', { name: 'New request' }).click();
  await dialog.getByLabel('What do you need?').selectOption('restore');
  await dialog.getByLabel('Memory ID').fill('not-an-id');
  await expect(dialog.getByRole('button', { name: 'Submit request' })).toBeDisabled();
  await dialog.getByLabel('Memory ID').fill(memoryId);
  await dialog.getByRole('button', { name: 'Submit request' }).click();
  await expect(dialog.getByRole('alert')).toContainText('Only a quarantined or deleted memory can be restored');
  await dialog.getByLabel('Memory ID').fill(deletedMemoryId);
  await dialog.getByRole('button', { name: 'Submit request' }).click();
  await expect(page.getByRole('dialog')).toHaveCount(0);
  const restore = page.locator('tr[data-request]').filter({ hasText: 'Old calibration notes' });
  await expect(restore).toContainText('Deleted');
  await expect(restore).toContainText('Personal');
  expect(requests.log).toEqual(['submit project_access nova-p viewer', 'submit restore']);
  expectClean(bff, errors);
});

test('a project access link opens the shared request form with its kind selected', async ({ page }) => {
  const requests = requestsFixture('user');
  const bff = await mockBff(page, 'user', withJoinableProject, [requests]);
  const errors = watch(page);
  await page.goto('/#/review?kind=project_access&new=1');
  const dialog = page.getByRole('dialog', { name: 'New request' });
  await expect(dialog.getByLabel('What do you need?')).toHaveValue('project_access');
  await expect(dialog.getByLabel('Project', { exact: true }).locator('option')).toHaveText(['Choose a project', 'nova-p']);
  await dialog.getByRole('button', { name: 'Cancel' }).click();
  await expect(dialog).toHaveCount(0);
  await expect(page).not.toHaveURL(/new=1/);
  expectClean(bff, errors);
});

test('withdraws an open request and keeps it under Withdrawn', async ({ page }) => {
  const requests = requestsFixture('user');
  const bff = await mockBff(page, 'user', undefined, [requests]);
  const errors = watch(page);
  await page.goto('/#/review');
  await row(page, requestIds.openPromotion).getByRole('button', { name: /^Withdraw/ }).click();
  await expect(page.getByRole('dialog')).toContainText('leaves the review queue');
  const withdraw = page.waitForRequest((r) => r.method() === 'POST' && r.url().endsWith(`/api/me/requests/${requestIds.openPromotion}/withdraw`));
  await page.getByRole('dialog').getByRole('button', { name: 'Withdraw' }).click();
  await withdraw;
  await expect(row(page, requestIds.openPromotion)).toHaveCount(0);
  await expect(tabs(page).getByRole('tab', { name: /Withdrawn\s*2/ })).toBeVisible();
  await tabs(page).getByRole('tab', { name: /Withdrawn/ }).click();
  await expect(row(page, requestIds.openPromotion)).toBeVisible();
  await expect(row(page, requestIds.openPromotion).getByRole('button', { name: /^Withdraw/ })).toHaveCount(0);
  expect(requests.log).toEqual([`withdraw ${requestIds.openPromotion}`]);
  expectClean(bff, errors);
});

test('a link opens one request, and an unknown one says so', async ({ page }) => {
  const bff = await mockBff(page, 'user');
  const errors = watch(page);
  await page.goto(`/#/review?tab=decided&id=${requestIds.rejected}`);
  const detail = page.getByRole('dialog', { name: 'Request' });
  await expect(detail).toContainText('Restore “Old calibration notes”');
  await expect(detail).toContainText('Superseded by the 2026 calibration');
  await expect(detail.getByRole('button', { name: 'Withdraw' })).toHaveCount(0);
  await detail.getByRole('button', { name: 'Close' }).click();
  await expect(page).not.toHaveURL(/id=/);
  await page.goto('/#/review?id=a0000000-0000-4000-8000-0000000000ff');
  await expect(page.getByRole('dialog', { name: 'Request not found' })).toBeVisible();
  expectClean(bff, errors);
});

test('admin: /review is the admin review page and never calls My requests', async ({ page }) => {
  const bff = await mockBff(page, 'admin');
  const errors = watch(page);
  await page.goto('/#/review');
  await expect(page.getByRole('heading', { level: 1 })).not.toHaveText('My requests');
  expect(bff.calls.filter((c) => c.includes('/api/me/requests'))).toEqual([]);
  expectClean(bff, errors);
});
