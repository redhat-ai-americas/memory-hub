import { expect, test } from '@playwright/test';
import { mockBff } from './fixtures';

/**
 * Screen registry (src/routes/<role>/*.tsx) and menu layout (src/nav.ts): the
 * menu follows the redesign's order, and a path resolves per role.
 */
/** The base screens keep the design's order; a page PR adds its item without editing this list. */
const inOrder = (items: string[], expected: string[]) => items.filter((t) => expected.includes(t));
const menu = async (page: import('@playwright/test').Page) =>
  (await page.getByRole('navigation', { name: 'Primary' }).getByRole('link').allInnerTexts()).map((t) => t.replace(/\s*\d+$/, '').trim());

test('user menu follows the design layout', async ({ page }) => {
  await mockBff(page, 'user');
  await page.goto('/#/overview');
  await expect(page.getByRole('heading', { level: 1 })).toContainText('Overview');
  const userBase = ['Overview', 'Memory browser', 'Search playground', 'Entities', 'Projects', 'Retrieval checks', 'My agents & API keys', 'My curation rules'];
  expect(inOrder(await menu(page), userBase)).toEqual(userBase);
});

test('admin menu follows the design layout', async ({ page }) => {
  await mockBff(page, 'admin');
  await page.goto('/#/overview');
  await expect(page.getByRole('heading', { level: 1 })).toContainText('Tenant overview');
  const adminBase = ['Tenant overview', 'Users & access', 'Agents & identities', 'OAuth clients & keys', 'Projects', 'Content moderation', 'Contradictions', 'Curation rules', 'Retrieval health & operations'];
  expect(inOrder(await menu(page), adminBase)).toEqual(adminBase);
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
