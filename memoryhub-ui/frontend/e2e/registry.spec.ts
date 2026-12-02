import { expect, test } from '@playwright/test';
import { mockBff } from './fixtures';

/**
 * Screen registry (src/routes/<role>/*.tsx) and menu layout (src/nav.ts): the
 * menu follows the redesign's order, and a path resolves per role.
 */
const menu = async (page: import('@playwright/test').Page) =>
  (await page.getByRole('navigation', { name: 'Primary' }).getByRole('link').allInnerTexts()).map((t) => t.replace(/\s*\d+$/, '').trim());

test('user menu follows the design layout', async ({ page }) => {
  await mockBff(page, 'user');
  await page.goto('/#/overview');
  await expect(page.getByRole('heading', { level: 1 })).toContainText('Overview');
  expect(await menu(page)).toEqual(['Overview', 'Memory browser', 'Search playground', 'Entities', 'Projects', 'My agents & API keys', 'My curation rules']);
});

test('admin menu follows the design layout', async ({ page }) => {
  await mockBff(page, 'admin');
  await page.goto('/#/overview');
  await expect(page.getByRole('heading', { level: 1 })).toContainText('Tenant overview');
  expect(await menu(page)).toEqual(['Tenant overview', 'Agents & identities', 'OAuth clients & keys', 'Projects', 'Content moderation', 'Contradictions', 'Curation rules']);
});

test('user: a screen moved into a hub keeps working', async ({ page }) => {
  await mockBff(page, 'user');
  await page.goto('/#/clients');
  await expect(page).toHaveURL(/#\/identities\?view=keys/);
});

test("admin: a user-only screen explains why it is closed", async ({ page }) => {
  await mockBff(page, 'admin');
  await page.goto('/#/entities');
  await expect(page.getByText('Not available to platform admins')).toBeVisible();
  await expect(page).toHaveURL(/#\/entities/);
});

test('user: an admin-only screen explains why it is closed', async ({ page }) => {
  await mockBff(page, 'user');
  await page.goto('/#/review');
  await expect(page.getByText('Only platform admins can open this')).toBeVisible();
});

test('an unknown path goes to the overview', async ({ page }) => {
  await mockBff(page, 'user');
  await page.goto('/#/no-such-screen');
  await expect(page).toHaveURL(/#\/overview/);
});

test('a detail path lights up its menu item', async ({ page }) => {
  await mockBff(page, 'admin');
  await page.goto('/#/project/atlas');
  await expect(page.getByRole('navigation', { name: 'Primary' }).getByRole('link', { name: /^Projects/ })).toHaveAttribute('aria-current', 'page');
});
