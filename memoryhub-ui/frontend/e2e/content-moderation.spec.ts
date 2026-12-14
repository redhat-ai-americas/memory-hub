import { expect, test } from '@playwright/test';
import { mockBff } from './fixtures';
import { LIVE, memoryBrowser } from './memories.fixtures';

test('moderator changes weight through one audited bulk operation', async ({ page }) => {
  const mock = memoryBrowser('admin');
  const bff = await mockBff(page, 'admin', undefined, [mock]);
  await page.goto('/#/memories');
  const row = page.getByRole('row', { name: /Gripper torque limit/ });
  await row.getByRole('checkbox').check();
  await page.getByRole('button', { name: 'Set weight' }).click();
  const dialog = page.getByRole('dialog');
  await dialog.getByLabel('Weight (0–1)').fill('1.2');
  await expect(dialog.getByRole('button', { name: 'Set weight' })).toBeDisabled();
  await dialog.getByLabel('Weight (0–1)').fill('0.35');
  await dialog.getByRole('button', { name: 'Set weight' }).click();
  await expect(page.getByText('Weight updated for 1 memory.')).toBeVisible();
  expect(mock.rows.find((item) => item.id === LIVE)?.weight).toBe(0.35);
  expect(mock.calls).toContain('POST /api/memories/bulk');
  expect(bff.unknown).toEqual([]);
});
