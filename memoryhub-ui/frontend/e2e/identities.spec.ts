import { expect, test, type Page } from '@playwright/test';
import { mockBff, type MockedBff } from './fixtures';
import identitiesFixture, { LINKABLE_KEY, TAKEN_KEY } from './identities.fixtures';

const watch = (page: Page) => {
  const errors: string[] = [];
  page.on('pageerror', (e) => errors.push(e.stack || e.message));
  return errors;
};

const expectClean = (bff: MockedBff, errors: string[]) => {
  expect(bff.unknown, `calls to endpoints the BFF does not serve:\n${bff.unknown.join('\n')}`).toEqual([]);
  expect(errors, errors.join('\n')).toEqual([]);
};

const row = (page: Page, clientId: string) => page.locator(`tr[data-identity="${clientId}"]`);
const panel = (page: Page) => page.getByRole('complementary', { name: 'Identity details' });

test('role scopes are visible to the owner but only an admin can change them', async ({ page }) => {
  const ids = identitiesFixture('user');
  const bff = await mockBff(page, 'user', undefined, [ids]);
  const errors = watch(page);
  await page.goto('/#/identities?id=claude-code-mchen');
  const roles = panel(page).getByRole('region', { name: 'Role scopes' });
  await expect(roles.getByText('researcher')).toBeVisible();
  await expect(roles.getByRole('button', { name: 'Assign' })).toHaveCount(0);
  await expect(roles.getByRole('button', { name: 'Revoke researcher' })).toHaveCount(0);
  expectClean(bff, errors);
});

test('admin grants and revokes memory role scopes for an agent', async ({ page }) => {
  const ids = identitiesFixture('admin');
  const bff = await mockBff(page, 'admin', undefined, [ids]);
  const errors = watch(page);
  await page.goto('/#/identities?id=curator-agent');
  const roles = panel(page).getByRole('region', { name: 'Role scopes' });
  await expect(roles.getByText('curator')).toBeVisible();
  await roles.getByLabel('Role scope').fill('editor');
  await roles.getByRole('button', { name: 'Assign' }).click();
  await expect(roles.getByText('editor')).toBeVisible();
  await roles.getByRole('button', { name: 'Revoke curator' }).click();
  await expect(roles.getByText('curator')).toHaveCount(0);
  expect(ids.log).toContain('grant curator-agent editor');
  expect(ids.log).toContain('revoke curator-agent curator');
  expectClean(bff, errors);
});

test('admin identity page follows the reference directory layout without exposing personal activity', async ({ page }) => {
  const ids = identitiesFixture('admin');
  const bff = await mockBff(page, 'admin', undefined, [ids]);
  const errors = watch(page);
  await page.goto('/#/identities');
  await expect(page.getByRole('tab', { name: /Identities/ })).toBeVisible();
  await expect(page.locator('tr[data-person="mchen"]')).toBeVisible();
  await expect(page.locator('tr[data-person="mchen"]')).toContainText('analyst');
  await expect(page.locator('tr[data-person="dosei"]')).toContainText('Dashboard admin');
  await expect(page.getByRole('columnheader', { name: 'Acts for' })).toBeVisible();
  await expect(page.getByRole('columnheader', { name: 'Last call' })).toBeVisible();
  await expect(page.getByRole('region', { name: 'Credentials behind these identities' })).toContainText('Service identities');
  await expect(page.getByRole('region', { name: 'Credentials behind these identities' })).toContainText(/Service API keys\s*1/);
  await expect(page.getByRole('region', { name: 'Credentials behind these identities' })).toContainText('Personal agent keys are excluded');
  await expect(page.getByRole('region', { name: 'Memory roles' })).toContainText('curator');
  await expect(row(page, 'claude-code-mchen')).toContainText('Not visible');
  await page.getByRole('tab', { name: /Roles/ }).click();
  await expect(page.getByRole('region', { name: 'Memory roles' })).toContainText('curator');
  await expect(page.getByRole('region', { name: 'Memory roles' }).getByRole('row', { name: /curator/ })).toContainText('2');
  await expect(page.getByRole('region', { name: 'Credentials behind these identities' })).toHaveCount(0);
  await page.getByRole('button', { name: 'Assign role' }).click();
  const dialog = page.getByRole('dialog', { name: 'Assign memory role' });
  await dialog.getByLabel('Agent').selectOption('curator-agent');
  await dialog.getByLabel('Memory role').fill('editor');
  await dialog.getByRole('button', { name: 'Assign role' }).click();
  await expect(panel(page)).toContainText('editor');
  expect(ids.log).toContain('grant curator-agent editor');
  expectClean(bff, errors);
});

test.describe('user: My agents', () => {
  test('lists their agents with owner and status, and filters by status on the server', async ({ page }) => {
    const bff = await mockBff(page, 'user');
    const errors = watch(page);
    await page.goto('/#/identities');
    await expect(row(page, 'claude-code-mchen')).toContainText('Active');
    await expect(row(page, 'cursor-mchen')).toContainText('New');
    await expect(row(page, 'cursor-mchen')).toContainText('Never');
    await expect(row(page, 'old-notebook-mchen')).toContainText('Stale');
    await expect(row(page, 'retired-bot-mchen')).toContainText('Revoked');
    await expect(row(page, 'claude-code-mchen')).toContainText('You');
    // Only their own agents; a person has no identity-type filter.
    await expect(row(page, 'copilot-jlee')).toHaveCount(0);
    await expect(page.getByRole('group', { name: 'Identity type' })).toHaveCount(0);

    const filtered = page.waitForRequest((r) => r.url().includes('/api/identities?status=stale'));
    await page.getByRole('group', { name: 'Status' }).getByRole('button', { name: 'Stale' }).click();
    await filtered;
    await expect(page.locator('tr[data-identity]')).toHaveCount(1);
    await expect(row(page, 'old-notebook-mchen')).toBeVisible();
    await expect(page).toHaveURL(/status=stale/);
    expectClean(bff, errors);
  });

  test('shows the last 24 hours of activity and manages named API keys', async ({ page }) => {
    const ids = identitiesFixture('user');
    const bff = await mockBff(page, 'user', undefined, [ids]);
    const errors = watch(page);
    await page.goto('/#/identities?id=claude-code-mchen');
    const details = panel(page);
    await expect(details.getByRole('heading', { name: 'claude-code (Maya)' })).toBeVisible();
    const day = details.getByRole('region', { name: 'Last 24 hours' });
    await expect(day).toContainText('Searches7');
    await expect(day).toContainText('Writes3');
    await expect(day).toContainText('Denied1');
    await expect(day.getByRole('img', { name: /Events per hour, last 24 hours: 11 in total/ })).toBeVisible();

    const keys = details.getByRole('list', { name: 'API keys of claude-code-mchen' });
    await expect(keys.locator('li[data-key="k1"]')).toContainText('laptop');
    await expect(keys.locator('li[data-key="k1"]')).toContainText('Last used');
    await expect(keys.locator('li[data-key="k2"]')).toContainText('Revoked');
    await expect(keys.locator('li[data-key="k2"]')).toContainText('by you');
    await expect(keys.getByRole('button', { name: 'Revoke old desktop' })).toHaveCount(0);

    await details.getByRole('button', { name: 'New API key' }).click();
    const dialog = page.getByRole('dialog');
    await expect(dialog.getByRole('button', { name: 'Issue key' })).toBeDisabled();
    await dialog.getByLabel('Label').fill('CI runner');
    await dialog.getByLabel('Expires').selectOption('30');
    const issued = page.waitForRequest((r) => r.method() === 'POST' && r.url().endsWith('/api/clients/claude-code-mchen/keys'));
    await dialog.getByRole('button', { name: 'Issue key' }).click();
    expect((await issued).postDataJSON()).toEqual({ label: 'CI runner', expires_in_days: 30 });
    await expect(details.getByTestId('new-api-key')).toHaveText('mh_live_n1_secretvalue');
    await expect(keys.locator('li[data-key="new-1"]')).toContainText('Never used');
    // Shown once: dismissing drops the plaintext for good.
    await details.getByRole('button', { name: 'Dismiss' }).click();
    await expect(page.getByText('mh_live_n1_secretvalue')).toHaveCount(0);

    await keys.getByRole('button', { name: 'Revoke laptop' }).click();
    await expect(page.getByRole('dialog')).toContainText('Its other keys and OAuth credentials keep working.');
    await page.getByRole('dialog').getByRole('button', { name: 'Revoke key' }).click();
    await expect(keys.locator('li[data-key="k1"]')).toContainText('Revoked');
    expect(ids.log).toEqual(['issue claude-code-mchen CI runner 30', 'revoke claude-code-mchen k1']);
    expectClean(bff, errors);
  });

  test('links an existing agent by showing its API key', async ({ page }) => {
    const ids = identitiesFixture('user');
    const bff = await mockBff(page, 'user', undefined, [ids]);
    const errors = watch(page);
    await page.goto('/#/identities');
    await expect(row(page, 'unowned-robot')).toHaveCount(0);
    await page.getByRole('button', { name: 'Link an existing agent' }).click();
    const dialog = page.getByRole('dialog');
    await expect(dialog.getByLabel('Agent API key')).toHaveAttribute('type', 'password');

    await dialog.getByLabel('Agent API key').fill('mh_live_wrong');
    await dialog.getByRole('button', { name: 'Link agent' }).click();
    await expect(dialog.getByRole('alert')).toContainText('No active client in this tenant holds that key');

    await dialog.getByLabel('Agent API key').fill(TAKEN_KEY);
    await dialog.getByRole('button', { name: 'Link agent' }).click();
    await expect(dialog.getByRole('alert')).toContainText('ask an Admin to reassign it');

    const link = page.waitForRequest((r) => r.method() === 'POST' && r.url().endsWith('/api/identities/link'));
    await dialog.getByLabel('Agent API key').fill(LINKABLE_KEY);
    await dialog.getByRole('button', { name: 'Link agent' }).click();
    expect((await link).postDataJSON()).toEqual({ api_key: LINKABLE_KEY });
    await expect(page.getByRole('dialog')).toHaveCount(0);
    await expect(row(page, 'unowned-robot')).toContainText('You');
    await expect(panel(page).getByRole('heading', { name: 'Unowned robot' })).toBeVisible();
    await expect(panel(page).getByTestId('owner-state')).toHaveText('You');
    // A person cannot reassign owners.
    await expect(panel(page).getByRole('button', { name: /owner/ })).toHaveCount(0);
    expect(ids.log).toEqual(['link unowned-robot']);
    expectClean(bff, errors);
  });

  test('opens from the user menu inside My agents & API keys', async ({ page }) => {
    const bff = await mockBff(page, 'user');
    const errors = watch(page);
    await page.goto('/#/identities');
    await expect(page.getByRole('heading', { level: 1 })).toHaveText('My agents & API keys');
    await expect(page.getByRole('button', { name: 'Register an agent' })).toBeEnabled();
    await page.getByRole('tab', { name: 'API keys & OAuth clients' }).click();
    await expect(page).toHaveURL(/view=keys/);
    expectClean(bff, errors);
  });
});

test.describe('admin: Agents & identities', () => {
  test('shows people in the directory without disclosing a user agent’s owner or activity', async ({ page }) => {
    const bff = await mockBff(page, 'admin');
    const errors = watch(page);
    await page.goto('/#/identities');
    await expect(row(page, 'copilot-jlee')).toContainText('Not visible');
    await expect(row(page, 'copilot-jlee')).toContainText('Bound to a person');
    await expect(row(page, 'copilot-jlee').locator('td').nth(2)).not.toContainText('jlee');
    await expect(row(page, 'retired-bot-mchen')).toContainText('Not visible');
    await expect(row(page, 'curator-agent')).toContainText('Active');
    await expect(row(page, 'curator-agent')).toContainText('You');
    await expect(row(page, 'ingest-svc')).toContainText('Stale');
    await expect(row(page, 'ingest-svc')).toContainText('tenant');

    await row(page, 'copilot-jlee').click();
    const details = panel(page);
    await expect(details.getByRole('heading', { name: 'Copilot (Jin)' })).toBeVisible();
    await expect(details.getByRole('region', { name: 'Last 24 hours' })).toContainText('not shown to admins');
    await expect(details.getByText('Searches')).toHaveCount(0);
    await expect(details.getByRole('img', { name: /Events per hour/ })).toHaveCount(0);
    await expect(details.locator('li[data-key="k4"]')).toContainText('Last use not visible');
    // Revoking protects the tenant, so an admin may revoke; issuing is the owner's.
    await expect(details.getByRole('button', { name: 'Revoke workstation' })).toBeVisible();
    await expect(details.getByRole('button', { name: 'New API key' })).toHaveCount(0);
    // Key history names a person (its owner) only to someone who may see the agent's activity.
    await expect(details.locator('li[data-key="k4"]')).toContainText('created');
    await expect(details).not.toContainText(/by (jlee|mchen)/);
    await expect(page.locator('tr[data-person="jlee"]')).toBeVisible();
    await expect(page.locator('tr[data-person="mchen"]')).toBeVisible();
    await expect(page.locator('a[href*="actor="]')).toHaveCount(0);
    expectClean(bff, errors);
  });

  test('sees service activity and issues keys only for their own service client', async ({ page }) => {
    const bff = await mockBff(page, 'admin');
    const errors = watch(page);
    await page.goto('/#/identities?id=curator-agent');
    const details = panel(page);
    await expect(details.getByRole('region', { name: 'Last 24 hours' })).toContainText('Searches42');
    await expect(details.getByRole('button', { name: 'New API key' })).toBeVisible();
    await page.goto('/#/identities?id=ingest-svc');
    await expect(panel(page).getByRole('heading', { name: 'ingest-svc' })).toBeVisible();
    await expect(panel(page).getByRole('region', { name: 'Last 24 hours' })).toContainText('Searches7');
    await expect(panel(page).getByRole('button', { name: 'New API key' })).toHaveCount(0);
    expectClean(bff, errors);
  });

  test('assigns, rejects and clears an owner', async ({ page }) => {
    const ids = identitiesFixture('admin');
    const bff = await mockBff(page, 'admin', undefined, [ids]);
    const errors = watch(page);
    await page.goto('/#/identities?id=ingest-svc');
    const details = panel(page);
    await expect(details.getByTestId('owner-state')).toHaveText('No owner');
    await details.getByRole('button', { name: 'Assign owner' }).click();
    await details.getByLabel('Owner username').fill('nobody');
    await details.getByRole('button', { name: 'Save owner' }).click();
    await expect(details.getByRole('alert')).toContainText('nobody is not a person in this deployment');

    const put = page.waitForRequest((r) => r.method() === 'PUT' && r.url().endsWith('/api/identities/ingest-svc/owner'));
    await details.getByLabel('Owner username').fill('jlee');
    await details.getByRole('button', { name: 'Save owner' }).click();
    expect((await put).postDataJSON()).toEqual({ owner: 'jlee' });
    await expect(details.getByTestId('owner-state')).toHaveText('Bound to a person');
    await expect(row(page, 'ingest-svc')).toContainText('Bound to a person');

    await details.getByRole('button', { name: 'Clear owner' }).click();
    await page.getByRole('dialog').getByRole('button', { name: 'Clear owner' }).click();
    await expect(details.getByTestId('owner-state')).toHaveText('No owner');
    expect(ids.log).toEqual(['owner ingest-svc=jlee', 'owner ingest-svc=∅']);
    expectClean(bff, errors);
  });

  test('filters the combined directory without exposing hidden user-agent status', async ({ page }) => {
    const bff = await mockBff(page, 'admin');
    const errors = watch(page);
    await page.goto('/#/identities');
    await expect(page.getByRole('button', { name: 'Link an existing agent' })).toHaveCount(0);
    await page.getByRole('group', { name: 'Identity type' }).getByRole('button', { name: 'Service agents' }).click();
    await expect(page.locator('tr[data-identity]')).toHaveCount(2);
    await page.getByRole('group', { name: 'Identity type' }).getByRole('button', { name: 'All', exact: true }).click();
    await page.getByLabel('Status', { exact: true }).selectOption('active');
    await expect(row(page, 'copilot-jlee')).toHaveCount(0);
    await expect(row(page, 'curator-agent')).toBeVisible();
    expect(bff.calls).toContain('GET /api/identities');
    expectClean(bff, errors);
  });
});
