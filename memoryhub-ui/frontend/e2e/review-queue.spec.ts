import { expect, test, type Page } from '@playwright/test';
import { mockBff, type MockedBff } from './fixtures';
import requestsFixture, { reviewIds } from './requests.fixtures';

const watch = (page: Page) => {
  const errors: string[] = [];
  page.on('pageerror', (e) => errors.push(e.stack || e.message));
  return errors;
};

const expectClean = (bff: MockedBff, errors: string[]) => {
  expect(bff.unknown, `calls to endpoints the BFF does not serve:\n${bff.unknown.join('\n')}`).toEqual([]);
  expect(errors, errors.join('\n')).toEqual([]);
};

const item = (page: Page, id: string) => page.locator(`button[data-review="${id}"]`);
const detail = (page: Page) => page.getByRole('region', { name: 'Request under review' });
const tabs = (page: Page) => page.getByRole('tablist', { name: 'Review queue' });

test.describe('admin: Review queue', () => {
  test('can reach requests beyond the first page', async ({ page }) => {
    const queue = requestsFixture('admin', { moreReviews: 50 });
    const bff = await mockBff(page, 'admin', undefined, [queue]);
    const errors = watch(page);
    await page.goto('/#/review');
    await expect(page.getByRole('navigation', { name: 'Review pages' })).toContainText('Page 1 of 2');
    await page.getByRole('navigation', { name: 'Review pages' }).getByRole('button', { name: 'Next' }).click();
    await expect(page).toHaveURL(/page=2/);
    await expect(page.getByRole('navigation', { name: 'Review pages' })).toContainText('Page 2 of 2');
    await expect(page.locator('button[data-review]')).toHaveCount(4);
    await expect(page.locator('button[data-review]').first()).toContainText('Additional request 47');
    expectClean(bff, errors);
  });

  test('lists what the admin may decide, by type, and records each opening', async ({ page }) => {
    const queue = requestsFixture('admin');
    const bff = await mockBff(page, 'admin', undefined, [queue]);
    const errors = watch(page);
    await page.goto('/#/review');
    await expect(page.getByRole('heading', { level: 1 })).toHaveText('Review queue');
    await expect(tabs(page).getByRole('tab', { name: 'Assigned to me' })).toBeVisible();
    await expect(tabs(page).getByRole('tab', { name: /Promotions/ })).toBeVisible();
    await expect(tabs(page).getByRole('tab', { name: 'Enterprise approvals' })).toBeVisible();
    await expect(tabs(page).getByRole('tab', { name: 'Quarantine follow-ups' })).toBeVisible();
    await expect(tabs(page).getByRole('tab', { name: /Hard-delete requests/ })).toBeVisible();
    await expect(tabs(page).getByRole('tab', { name: /Contradictions\s*1/ })).toBeVisible();
    await expect(page.locator('button[data-review]')).toHaveCount(4);
    await expect(item(page, reviewIds.promotion)).toContainText('Promotion · mchen');
    // Nothing opens on its own: opening is a read the requester sees.
    await expect(detail(page)).toContainText('Pick a request');
    expect(queue.log).toEqual([]);
    await item(page, reviewIds.promotion).click();
    await expect(detail(page)).toContainText('Every arm team needs this limit');
    await expect(detail(page)).toContainText('Gripper torque limit is 11.5 N·m. Full text.');
    await expect(detail(page).getByRole('region', { name: 'History' })).toContainText('Opened by a reviewer · dosei');

    await tabs(page).getByRole('tab', { name: /Hard-delete requests/ }).click();
    await expect(page).toHaveURL(/tab=hard_delete/);
    await expect(page.locator('button[data-review]')).toHaveCount(2);
    await item(page, reviewIds.hardDelete).click();
    await expect(detail(page).getByRole('heading')).toHaveText('Leaked token in a note');
    // React's development StrictMode mounts twice; a production build opens each request once.
    expect([...new Set(queue.log)]).toEqual([`read ${reviewIds.promotion}`, `read ${reviewIds.hardDelete}`]);
    expectClean(bff, errors);
  });

  test('takes a request, approves it with a reason, and keeps it under Decided', async ({ page }) => {
    const queue = requestsFixture('admin');
    const bff = await mockBff(page, 'admin', undefined, [queue]);
    const errors = watch(page);
    await page.goto(`/#/review?id=${reviewIds.promotion}`);
    await detail(page).getByRole('button', { name: 'Take', exact: true }).click();
    await expect(detail(page)).toContainText('Taken by you');
    await expect(tabs(page).getByRole('tab', { name: /Assigned to me/ })).toContainText('1');
    await expect(item(page, reviewIds.promotion)).toContainText('taken by you');
    await tabs(page).getByRole('tab', { name: 'Assigned to me' }).click();
    await expect(item(page, reviewIds.promotion)).toBeVisible();
    await item(page, reviewIds.promotion).click();
    const reason = detail(page).getByLabel('Reason (required; the requester sees it)');
    const approve = detail(page).getByRole('button', { name: 'Approve and promote' });
    await expect(approve).toBeDisabled();
    await reason.fill('   ');
    await expect(approve).toBeDisabled();
    await expect(detail(page).getByRole('button', { name: 'Reject' })).toBeDisabled();
    await reason.fill('Applies to every arm');
    const decision = page.waitForRequest((r) => r.method() === 'POST' && r.url().endsWith(`/api/review/${reviewIds.promotion}/decision`));
    await approve.click();
    expect((await decision).postDataJSON()).toEqual({ decision: 'approve', comment: 'Applies to every arm' });
    await expect(item(page, reviewIds.promotion)).toHaveCount(0);
    await tabs(page).getByRole('tab', { name: 'History' }).click();
    await item(page, reviewIds.promotion).click();
    await expect(detail(page)).toContainText('Approved');
    await expect(detail(page)).toContainText('Applies to every arm');
    await expect(detail(page).getByRole('button', { name: /Approve|Reject/ })).toHaveCount(0);
    expect(queue.log).toContain(`approve ${reviewIds.promotion} "Applies to every arm"`);
    expectClean(bff, errors);
  });

  test('refuses an own request and removes a memory for good only after confirmation', async ({ page }) => {
    const queue = requestsFixture('admin');
    const bff = await mockBff(page, 'admin', undefined, [queue]);
    const errors = watch(page);
    await page.goto(`/#/review?kind=hard_delete&id=${reviewIds.ownHardDelete}`);
    await detail(page).getByLabel('Reason (required; the requester sees it)').fill('Needs another reviewer');
    await detail(page).getByRole('button', { name: 'Reject' }).click();
    await expect(detail(page).getByRole('alert')).toContainText('You cannot decide your own request');

    await item(page, reviewIds.hardDelete).click();
    await detail(page).getByLabel('Reason (required; the requester sees it)').fill('Contains a leaked token');
    await detail(page).getByRole('button', { name: 'Remove for good' }).click();
    const confirm = page.getByRole('dialog', { name: 'Remove this memory for good?' });
    await expect(confirm).toContainText('cannot be restored');
    await confirm.getByRole('button', { name: 'Remove for good' }).click();
    await expect(page.locator('button[data-review]')).toHaveCount(1);
    expect(queue.log).toContain(`approve ${reviewIds.hardDelete} "Contains a leaked token"`);
    expectClean(bff, errors);
  });

  test('says so when the server cannot apply restore decisions yet', async ({ page }) => {
    const queue = requestsFixture('admin', { lifecycle: false });
    const bff = await mockBff(page, 'admin', undefined, [queue]);
    const errors = watch(page);
    await page.goto(`/#/review?id=${reviewIds.restore}`);
    await expect(detail(page)).toContainText('Deleted');
    await detail(page).getByLabel('Reason (required; the requester sees it)').fill('Restore after review');
    await detail(page).getByRole('button', { name: 'Approve and restore' }).click();
    await expect(detail(page).getByRole('alert')).toContainText('This server cannot apply restore decisions yet.');
    await expect(item(page, reviewIds.restore)).toBeVisible();
    // Rejecting needs no lifecycle, but it still needs a reason.
    await detail(page).getByRole('button', { name: 'Reject' }).click();
    await expect(item(page, reviewIds.restore)).toHaveCount(0);
    expectClean(bff, errors);
  });

  test('quarantine follow-ups use the shared restore decision path', async ({ page }) => {
    const queue = requestsFixture('admin', { quarantineFollowup: true });
    const bff = await mockBff(page, 'admin', undefined, [queue]);
    const errors = watch(page);
    await page.goto('/#/review?tab=quarantine');
    await expect(tabs(page).getByRole('tab', { name: /Quarantine follow-ups\s*1/ })).toBeVisible();
    await expect(item(page, reviewIds.quarantineRestore)).toBeVisible();
    await expect(item(page, reviewIds.restore)).toHaveCount(0);
    await item(page, reviewIds.quarantineRestore).click();
    await detail(page).getByLabel('Reason (required; the requester sees it)').fill('Quarantine cleared');
    await detail(page).getByRole('button', { name: 'Approve and restore' }).click();
    await expect(item(page, reviewIds.quarantineRestore)).toHaveCount(0);
    expect(queue.log).toContain(`approve ${reviewIds.quarantineRestore} "Quarantine cleared"`);
    expectClean(bff, errors);
  });

  test('contradiction reports are a tab of the queue', async ({ page }) => {
    const bff = await mockBff(page, 'admin');
    const errors = watch(page);
    await page.goto('/#/review');
    await tabs(page).getByRole('tab', { name: /Contradictions/ }).click();
    await expect(page).toHaveURL(/tab=contradictions/);
    await expect(page.getByRole('group', { name: 'Report state' })).toBeVisible();
    expect(bff.calls).toContain('GET /api/contradictions');
    expectClean(bff, errors);
  });

  test('reviews an owner-requested personal publication without seeing its source', async ({ page }) => {
    const queue = requestsFixture('admin', { privatePromotion: true });
    const bff = await mockBff(page, 'admin', undefined, [queue]);
    const errors = watch(page);
    await page.goto(`/#/review?tab=promotions&id=${reviewIds.privatePromotion}`);
    await expect(detail(page)).toContainText('Personal memory promotion request');
    await expect(detail(page)).toContainText('Memory owner');
    await expect(detail(page)).toContainText('Its content, identity, and activity remain private');
    await expect(detail(page)).not.toContainText('mchen');
    await expect(detail(page)).not.toContainText('Gripper torque limit');
    await expect(detail(page).getByRole('region', { name: 'History' })).toContainText('Private activity is not shown');
    expectClean(bff, errors);
  });
});

test.describe('user: requests go to platform admins', () => {
  test('does not offer a review tab to project managers', async ({ page }) => {
    const queue = requestsFixture('user');
    const bff = await mockBff(page, 'user', undefined, [queue]);
    const errors = watch(page);
    await page.goto('/#/review?tab=review');
    const reqTabs = page.getByRole('tablist', { name: 'Request state' });
    await expect(reqTabs.getByRole('tab')).toHaveCount(3);
    await expect(reqTabs.getByRole('tab', { name: 'Open' })).toBeVisible();
    await expect(page.getByText('A Platform Admin decides')).toBeVisible();
    expect(bff.calls).not.toContain('GET /api/review');
    expectClean(bff, errors);
  });

  test('a person with nothing to review sees no such tab', async ({ page }) => {
    const bff = await mockBff(page, 'user', (key, payload) =>
      key === 'GET /api/review' ? { ...(payload as object), items: [], counts: { promotion: 0, shared_knowledge: 0, project_access: 0, restore: 0, hard_delete: 0, contradiction: 0 } } : payload,
    );
    const errors = watch(page);
    await page.goto('/#/review');
    await expect(page.getByRole('tablist', { name: 'Request state' }).getByRole('tab')).toHaveCount(3);
    expectClean(bff, errors);
  });
});
