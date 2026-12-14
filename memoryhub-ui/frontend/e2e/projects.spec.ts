import { expect, test, type Page } from '@playwright/test';
import { mockBff, type MockedBff } from './fixtures';
import { campaignIds, teamIds } from './projects.fixtures';

/* Projects & teams (#720, #728) on the PR #752 contract. */

const watch = (page: Page) => {
  const errors: string[] = [];
  page.on('pageerror', (e) => errors.push(e.stack || e.message));
  return errors;
};

const expectClean = (bff: MockedBff, errors: string[]) => {
  expect(bff.unknown, `calls to endpoints the BFF does not serve:\n${bff.unknown.join('\n')}`).toEqual([]);
  expect(errors, errors.join('\n')).toEqual([]);
};

const bodies = (page: Page, method: string, pattern: RegExp) => {
  const seen: { path: string; body: unknown }[] = [];
  page.on('request', (r) => {
    const path = new URL(r.url()).pathname;
    if (r.method() === method && pattern.test(path)) {
      let body: unknown;
      try {
        body = r.postDataJSON();
      } catch {
        body = undefined;
      }
      seen.push({ path, body });
    }
  });
  return seen;
};

test('user: sees role, stats, quota and policy; viewers and open projects say what they allow', async ({ page }) => {
  const bff = await mockBff(page, 'user');
  const errors = watch(page);
  await page.goto('/#/projects');
  await expect(page.getByRole('heading', { level: 1 })).toHaveText('Projects & teams');
  await expect(page.getByRole('link', { name: 'Request to join…' })).toHaveAttribute('href', /#\/review\?kind=project_access&new=1/);
  const list = page.getByRole('navigation', { name: 'Records' });
  // The invite-only vault is not listed; the open lantern project is.
  await expect(list.getByRole('button')).toHaveCount(3);
  await expect(list).not.toContainText('vault');
  await expect(page.getByText('Your role: Contributor')).toBeVisible();
  await expect(page.locator('.stat4')).toContainText('Written by you42');
  await expect(page.locator('.stat4')).toContainText('Quota used80%');
  await expect(page.locator('.stat4')).toContainText('Open contradictions2');
  await expect(page.locator('.kv')).toContainText('Load at session start');
  await expect(page.locator('.evrow').filter({ hasText: 'vera' })).toContainText('Viewer');
  await expect(page.locator('.evrow').filter({ hasText: 'priya' })).toContainText('Project manager');
  await expect(page.getByText('A link shows which teams work on the project. It grants no access', { exact: false })).toBeVisible();
  await expect(page.getByRole('button', { name: 'Unlink navigators' })).toHaveCount(0);

  await list.getByRole('button', { name: /old-archive/ }).click();
  await expect(page.getByText('Archived 1 week ago by dosei.', { exact: false }).or(page.getByText(/Archived .* by dosei\./))).toBeVisible();
  expectClean(bff, errors);
});

test('user: joins an open project and leaves it', async ({ page }) => {
  const bff = await mockBff(page, 'user');
  const errors = watch(page);
  await page.goto('/#/projects?project=lantern');
  await expect(page.getByText('Open project', { exact: true }).first()).toBeVisible();
  await page.getByRole('button', { name: 'Join project' }).click();
  await expect(page.getByText('Your role: Contributor')).toBeVisible();
  expect(bff.calls).toContain('POST /api/projects/lantern/join');
  await page.getByRole('button', { name: 'Leave project…' }).click();
  await page.getByRole('dialog').getByRole('button', { name: 'Leave project' }).click();
  await expect.poll(() => bff.calls).toContain('DELETE /api/projects/lantern/members/mchen');
  expectClean(bff, errors);
});

test('user: teams show own and open ones; joining and leaving an open team', async ({ page }) => {
  const bff = await mockBff(page, 'user');
  const errors = watch(page);
  await page.goto('/#/projects?kind=teams');
  const list = page.getByRole('navigation', { name: 'Records' });
  await expect(list.getByRole('button')).toHaveCount(1);
  await expect(list).not.toContainText('skunkworks');
  await expect(page.getByRole('button', { name: 'Leave team' })).toBeVisible();
  await expect(page.getByRole('button', { name: '+ Add person' })).toHaveCount(0);
  await page.getByRole('button', { name: 'Leave team' }).click();
  await expect(page.getByRole('button', { name: 'Join team' })).toBeVisible();
  await page.getByRole('button', { name: 'Join team' }).click();
  await expect(page.getByRole('button', { name: 'Leave team' })).toBeVisible();
  expect(bff.calls).toEqual(expect.arrayContaining([`DELETE /api/teams/${teamIds.navigators}/members/mchen`, `POST /api/teams/${teamIds.navigators}/join`]));

  await page.getByRole('tab', { name: /Campaigns/ }).click();
  await expect(page.getByText('spring-cleanup').first()).toBeVisible();
  await expect(page.locator('.evrow').filter({ hasText: 'atlas-planner' }).getByText('Your project')).toBeVisible();
  expectClean(bff, errors);
});

test('admin: changes roles; ownership stays with owners and the last owner is kept', async ({ page }) => {
  const bff = await mockBff(page, 'admin');
  const errors = watch(page);
  const patches = bodies(page, 'PATCH', /\/api\/projects\/[^/]+\/members\//);
  await page.goto('/#/projects?project=atlas-planner');
  await expect(page.getByRole('columnheader', { name: 'Owner' })).toBeVisible();
  await expect(page.getByRole('row').filter({ hasText: 'lantern' })).toContainText('No owner');
  await page.getByLabel('Project role of mchen').selectOption('viewer');
  await expect(page.getByText('mchen is now Viewer of atlas-planner.')).toBeVisible();
  expect(patches.at(-1)).toEqual({ path: '/api/projects/atlas-planner/members/mchen', body: { role: 'viewer' } });
  await expect(page.getByLabel('Project role of mchen').locator('option')).toHaveText(['Owner', 'Project manager', 'Contributor', 'Viewer']);
  // dosei is the only owner: demoting them is refused by the backend and the toast says why.
  await page.getByLabel('Project role of dosei').selectOption('admin');
  await expect(page.getByText('Cannot remove the last project owner')).toBeVisible();
  await expect(page.getByLabel('Project role of dosei')).toHaveValue('owner');

  // In vault, dosei is a project manager: no Owner option, and the owner's role is not editable.
  await page.goto('/#/projects?project=vault');
  await expect(page.getByLabel('Project role of priya')).toHaveCount(0);
  await expect(page.locator('.detail-grid tr').filter({ hasText: 'priya' })).toContainText('Owner');
  expectClean(bff, errors);
});

test('admin: edits quota and memory policy; only changed fields are sent', async ({ page }) => {
  const bff = await mockBff(page, 'admin');
  const errors = watch(page);
  const sent = bodies(page, 'PATCH', /^\/api\/projects\/[^/]+$/);
  await page.goto('/#/projects?project=atlas-planner');
  await page.locator('.card').filter({ hasText: 'Quota and memory policy' }).getByRole('button', { name: 'Edit' }).click();
  await page.getByLabel('Memory quota').fill('1000');
  await page.getByLabel('Agent loading').selectOption('on_demand');
  await page.getByLabel('Default lifetime (days)').fill('30');
  await page.getByRole('button', { name: 'Save settings' }).click();
  await expect(page.getByText('atlas-planner settings saved.')).toBeVisible();
  expect(sent.at(-1)?.body).toEqual({ memory_quota: 1000, memory_policy: { agent_loading: 'on_demand', default_ttl_days: 30 } });
  await expect(page.locator('.kv').first()).toContainText('1,000 memories');
  await expect(page.locator('.kv').first()).toContainText('30 days');
  expectClean(bff, errors);
});

test('admin: archive makes a project read-only, unarchive restores it', async ({ page }) => {
  const bff = await mockBff(page, 'admin');
  const errors = watch(page);
  await page.goto('/#/projects?project=atlas-planner');
  await page.getByRole('button', { name: 'Archive' }).click();
  await page.getByRole('dialog').getByRole('button', { name: 'Archive' }).click();
  await expect(page.getByText('atlas-planner archived — read-only.')).toBeVisible();
  await page.getByRole('tab', { name: /Archived/ }).click();
  await page.getByRole('row', { name: /atlas-planner/ }).click();
  await expect(page.getByText(/Archived .* by dosei\./)).toBeVisible();
  await expect(page.getByRole('button', { name: 'Add member' })).toHaveCount(0);
  await expect(page.getByLabel('Project role of mchen')).toHaveCount(0);
  await expect(page.locator('.card').filter({ hasText: 'Quota and memory policy' }).getByRole('button', { name: 'Edit' })).toHaveCount(0);
  await page.getByRole('button', { name: 'Unarchive' }).click();
  await page.getByRole('dialog').getByRole('button', { name: 'Unarchive' }).click();
  await expect(page.getByText('atlas-planner is writable again.')).toBeVisible();
  expect(bff.calls).toEqual(expect.arrayContaining(['POST /api/projects/atlas-planner/archive', 'POST /api/projects/atlas-planner/unarchive']));
  expectClean(bff, errors);
});

test('admin: delete needs an archived project and a typed confirmation', async ({ page }) => {
  const bff = await mockBff(page, 'admin');
  const errors = watch(page);
  const sent = bodies(page, 'POST', /\/delete$/);
  await page.goto('/#/projects?project=atlas-planner');
  await expect(page.getByRole('button', { name: 'Delete project…' })).toHaveCount(0);
  await page.goto('/#/projects?kind=archived&project=old-archive');
  await page.getByRole('button', { name: 'Delete project…' }).click();
  const dialog = page.getByRole('dialog');
  await expect(dialog).toContainText('It never deletes memories');
  await expect(dialog.getByRole('button', { name: 'Delete project' })).toBeDisabled();
  await dialog.getByLabel('Type old-archive to confirm').fill('old-archive');
  await dialog.getByRole('button', { name: 'Delete project' }).click();
  await expect(page.getByText('old-archive deleted. The audit log keeps the record.')).toBeVisible();
  expect(sent.at(-1)).toEqual({ path: '/api/projects/old-archive/delete', body: { confirm: 'old-archive' } });
  await expect(page.getByText('No archived projects')).toBeVisible();
  expectClean(bff, errors);
});

test('admin: enrolls a project in a campaign and links a team', async ({ page }) => {
  const bff = await mockBff(page, 'admin');
  const errors = watch(page);
  const posts = bodies(page, 'POST', /\/api\/projects\/vault\/(campaigns|teams)$/);
  await page.goto('/#/projects?project=vault');
  await expect(page.getByLabel('Campaign to enroll in').locator('option')).toHaveText(['Choose an active campaign', 'spring-cleanup']);
  await page.getByLabel('Campaign to enroll in').selectOption(campaignIds.spring);
  await page.getByRole('button', { name: 'Enroll' }).click();
  await expect(page.getByText('vault enrolled in spring-cleanup.')).toBeVisible();
  await page.getByLabel('Team to link').selectOption(teamIds.skunkworks);
  await page.getByRole('button', { name: 'Link team' }).click();
  await expect(page.getByText('skunkworks now works on vault.')).toBeVisible();
  expect(posts.map((p) => p.body)).toEqual([{ campaign_id: campaignIds.spring }, { team_id: teamIds.skunkworks }]);
  await page.getByRole('button', { name: 'Unlink skunkworks' }).click();
  await expect.poll(() => bff.calls).toContain(`DELETE /api/projects/vault/teams/${teamIds.skunkworks}`);
  expectClean(bff, errors);
});

test('admin: creates a team, adds a lead and keeps at least one lead', async ({ page }) => {
  const bff = await mockBff(page, 'admin');
  const errors = watch(page);
  await page.goto('/#/projects?kind=teams');
  await page.getByRole('button', { name: 'Create team' }).click();
  await page.getByLabel('Team name').fill('firmware');
  await page.getByRole('dialog').getByRole('button', { name: 'Create team' }).click();
  await expect(page.getByText('Team firmware created. You lead it.')).toBeVisible();
  await expect(page.getByRole('heading', { name: 'firmware' })).toBeVisible();
  // The only lead cannot step down.
  await page.getByRole('button', { name: 'Make member' }).click();
  await expect(page.getByText('A team keeps at least one lead')).toBeVisible();
  expect(bff.calls).toContain('POST /api/teams');
  expectClean(bff, errors);
});

test('admin: creates and completes a campaign through the shared project API', async ({ page }) => {
  const bff = await mockBff(page, 'admin');
  const errors = watch(page);
  await page.goto('/#/projects?kind=campaigns');
  await page.getByRole('button', { name: 'Create campaign' }).click();
  const dialog = page.getByRole('dialog');
  await dialog.getByLabel('Name').fill('winter-readiness');
  await dialog.getByLabel('Description').fill('Prepare shared procedures');
  await dialog.getByLabel('Default lifetime in days').fill('60');
  await dialog.getByRole('button', { name: 'Create campaign' }).click();
  await expect(page.getByText('winter-readiness')).toBeVisible();
  const row = page.getByRole('row').filter({ hasText: 'winter-readiness' });
  await row.getByRole('button', { name: 'Edit' }).click();
  await dialog.getByLabel('Status').selectOption('completed');
  await dialog.getByRole('button', { name: 'Save campaign' }).click();
  await expect(row).toContainText('completed');
  await expect(row.getByRole('button', { name: 'Edit' })).toHaveCount(0);
  expect(bff.calls).toContain('POST /api/campaigns');
  expect(bff.calls.some((call) => call.startsWith('PATCH /api/campaigns/'))).toBe(true);
  expectClean(bff, errors);
});
