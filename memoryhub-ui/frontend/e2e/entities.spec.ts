import { expect, test } from '@playwright/test';
import { entityId, mockBff } from './fixtures';

test('entity details send name, type and aliases to the shared API', async ({ page }) => {
  const bff = await mockBff(page, 'user');
  await page.goto(`/#/entity/${entityId}`);
  await expect(page.getByRole('link', { name: 'Graph' })).toHaveAttribute('href', new RegExp(`entity=${entityId}.*view=graph|view=graph.*entity=${entityId}`));
  await expect(page.getByRole('link', { name: 'Timeline' })).toHaveAttribute('href', new RegExp(`entity=${entityId}.*view=timeline|view=timeline.*entity=${entityId}`));
  await page.getByRole('button', { name: 'Edit details' }).click();
  await page.getByLabel('Name', { exact: true }).fill('Atlas gripper 2');
  await page.getByLabel('Type', { exact: true }).selectOption('organization');
  await page.getByLabel('Aliases').fill('Atlas end effector\nManipulator');
  const edited = page.waitForRequest((request) => request.method() === 'PATCH' &&
    request.url().endsWith(`/api/entities/${entityId}`));
  await page.getByRole('button', { name: 'Save' }).click();
  expect((await edited).postDataJSON()).toEqual({
    name: 'Atlas gripper 2', entity_type: 'organization',
    aliases: ['Atlas end effector', 'Manipulator'],
  });
  expect(bff.unknown).toEqual([]);
});
