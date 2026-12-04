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

test('admin grants and revokes memory roles for an agent', async ({ page }) => {
  const ids = identitiesFixture('admin');
  const bff = await mockBff(page, 'admin', undefined, [ids]);
  const errors = watch(page);
  await page.goto('/#/identities');
  await row(page, 'curator-agent').getByRole('button', { name: 'Edit roles' }).click();
  const dialog = page.getByRole('dialog', { name: 'Assign memory role' });
  const roles = dialog.getByRole('region', { name: 'Current memory roles' });
  await expect(roles).toContainText('curator');
  await dialog.getByLabel('Memory role', { exact: true }).fill('editor');
  await dialog.getByRole('button', { name: 'Assign role' }).click();
  await expect(roles).toContainText('editor');
  await dialog.getByRole('button', { name: 'Remove curator from curator-agent' }).click();
  await expect(roles).not.toContainText('curator');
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
  await expect(page.locator('tr[data-person="dosei"]')).toContainText('active');
  await expect(page.getByRole('columnheader', { name: 'Acts for' })).toBeVisible();
  await expect(page.getByRole('columnheader', { name: 'Last call' })).toBeVisible();
  await expect(page.getByRole('region', { name: 'Credentials behind these identities' })).toContainText('Service identities');
  await expect(page.getByRole('region', { name: 'Credentials behind these identities' })).toContainText(/Service API keys\s*1/);
  await expect(page.getByRole('region', { name: 'Credentials behind these identities' })).toContainText('Personal keys and key activity stay private');
  await expect(page.getByRole('region', { name: 'Memory roles' })).toContainText('curator');
  await expect(row(page, 'claude-code-mchen')).toContainText('mchen');
  await page.getByRole('tab', { name: /Roles/ }).click();
  await expect(page.getByRole('region', { name: 'Memory roles' })).toContainText('curator');
  await expect(page.getByRole('region', { name: 'Memory roles' }).getByRole('row', { name: /curator/ })).toContainText('2');
  await expect(page.getByRole('region', { name: 'Credentials behind these identities' })).toHaveCount(0);
  await page.getByRole('button', { name: 'Assign role' }).click();
  const dialog = page.getByRole('dialog', { name: 'Assign memory role' });
  await dialog.getByLabel('Assign to').selectOption('client');
  await dialog.getByLabel('Agent identity').selectOption('curator-agent');
  await dialog.getByLabel('Memory role', { exact: true }).fill('editor');
  await dialog.getByRole('button', { name: 'Assign role' }).click();
  await expect(dialog.getByRole('region', { name: 'Current memory roles' })).toContainText('editor');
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
  test('shows directory metadata without exposing keys or memories', async ({ page }) => {
    const bff = await mockBff(page, 'admin');
    const errors = watch(page);
    await page.goto('/#/identities');
    await expect(row(page, 'copilot-jlee')).toContainText('jlee');
    await expect(row(page, 'copilot-jlee')).toContainText('active');
    await expect(row(page, 'retired-bot-mchen')).toContainText('revoked');
    await expect(row(page, 'curator-agent')).toContainText('dosei');
    await expect(row(page, 'ingest-svc')).toContainText('stale');
    await expect(row(page, 'ingest-svc')).toContainText('tenant');
    await expect(panel(page)).toHaveCount(0);
    await expect(page.locator('li[data-key]')).toHaveCount(0);
    expectClean(bff, errors);
  });

  test('shows aggregate service credentials but no personal key details', async ({ page }) => {
    const bff = await mockBff(page, 'admin');
    const errors = watch(page);
    await page.goto('/#/identities');
    const summary = page.getByRole('region', { name: 'Credentials behind these identities' });
    await expect(summary).toContainText(/Service identities\s*2/);
    await expect(summary).toContainText(/Service API keys\s*1/);
    await expect(summary).toContainText('Personal keys and key activity stay private');
    await expect(page.locator('li[data-key]')).toHaveCount(0);
    expectClean(bff, errors);
  });

  test('links an unowned user agent to a person', async ({ page }) => {
    const ids = identitiesFixture('admin');
    const bff = await mockBff(page, 'admin', undefined, [ids]);
    const errors = watch(page);
    await page.goto('/#/identities');
    await page.locator('tr[data-person="jlee"]').getByRole('button', { name: 'Link agent' }).click();
    const dialog = page.getByRole('dialog', { name: 'Link an agent to jlee' });
    await dialog.getByLabel('User agent').selectOption('unowned-robot');
    await dialog.getByRole('button', { name: 'Link agent' }).click();
    await expect(row(page, 'unowned-robot')).toContainText('jlee');
    expect(ids.log).toContain('owner unowned-robot=jlee');
    expectClean(bff, errors);
  });

  test('filters the combined directory by type and status', async ({ page }) => {
    const bff = await mockBff(page, 'admin');
    const errors = watch(page);
    await page.goto('/#/identities');
    await page.getByRole('group', { name: 'Identity type' }).getByRole('button', { name: 'Service agents' }).click();
    await expect(page.locator('tr[data-identity]')).toHaveCount(2);
    await page.getByRole('group', { name: 'Identity type' }).getByRole('button', { name: 'All', exact: true }).click();
    await page.getByLabel('Status', { exact: true }).selectOption('active');
    await expect(row(page, 'copilot-jlee')).toBeVisible();
    await expect(row(page, 'ingest-svc')).toHaveCount(0);
    expectClean(bff, errors);
  });
});
