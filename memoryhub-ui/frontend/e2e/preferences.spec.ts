import { expect, test, type Page } from '@playwright/test';
import { mockBff, reply, type MockedBff } from './fixtures';
import { createPreferencesMock, minutesAgo } from './preferences.fixtures';

const watch = (page: Page) => {
  const errors: string[] = [];
  page.on('pageerror', (e) => errors.push(e.stack || e.message));
  return errors;
};

const expectClean = (bff: MockedBff, errors: string[]) => {
  expect(bff.unknown, `calls to endpoints the BFF does not serve:\n${bff.unknown.join('\n')}`).toEqual([]);
  expect(errors, errors.join('\n')).toEqual([]);
};

const menu = async (page: Page) =>
  (await page.getByRole('navigation', { name: 'Primary' }).getByRole('link').allInnerTexts()).map((t) => t.replace(/\s*\d+$/, '').trim());

const save = (page: Page) => page.getByRole('button', { name: 'Save changes' });
const revision = (page: Page) => page.getByTestId('profile-revision');

test('a person enables named promotion invitations and can revoke one without opening all private memories', async ({ page }) => {
  const mock = createPreferencesMock('user');
  const bff = await mockBff(page, 'user', undefined, [mock.fixture]);
  const errors = watch(page);
  await page.goto('/#/preferences');
  await expect(page.getByLabel('Let others propose promoting my memories')).toBeEnabled();
  await page.getByLabel('Let others propose promoting my memories').click();
  await expect(page.getByLabel('Personal memory ID')).toBeVisible();
  await page.getByLabel('Personal memory ID').fill('11111111-1111-4111-8111-111111111111');
  await page.getByLabel("Person's sign-in name").fill('jlee');
  await page.getByRole('button', { name: 'Send invitation' }).click();
  await expect(page.getByText('My personal memory · jlee')).toBeVisible();
  await page.getByRole('button', { name: 'Revoke' }).click();
  await expect(page.getByText('My personal memory · jlee')).toHaveCount(0);
  expect(mock.log.invitations).toEqual(['invite 11111111-1111-4111-8111-111111111111 jlee', 'revoke invite-1']);
  expectClean(bff, errors);
});

test('a person saves writing defaults and a profile from a template; the request carries only what changed', async ({ page }) => {
  const mock = createPreferencesMock('user');
  const bff = await mockBff(page, 'user', undefined, [mock.fixture]);
  const errors = watch(page);
  await page.goto('/#/overview');
  await expect(page.getByRole('heading', { level: 1 })).toHaveText('Overview');
  // The design's Account group: Preferences & privacy is the last item, also in the account menu.
  expect((await menu(page)).at(-1)).toBe('Preferences & privacy');
  await page.getByRole('button', { name: /account menu/ }).click();
  await page.locator('.mast').getByRole('link', { name: 'Preferences & privacy' }).click();
  await expect(page.getByRole('heading', { level: 1 })).toHaveText('Preferences & privacy');
  await expect(page.getByText("your tenant's defaults apply")).toBeVisible();
  await expect(revision(page)).toHaveText('Profile revision 0 · default');
  await expect(save(page)).toBeDisabled();

  await page.getByLabel(/Default weight/).fill('45');
  await page.getByRole('radio', { name: /Conservative/ }).check();
  await page.getByLabel('Add a topic to never store').fill('  my   salary ');
  await page.getByRole('button', { name: 'Add', exact: true }).click();
  await page.getByLabel('Add a topic to never store').fill('MY SALARY');
  await page.getByRole('button', { name: 'Add', exact: true }).click();
  await expect(page.locator('.chip')).toHaveText(['my salary×']);
  await expect(revision(page)).toContainText('unsaved changes');
  await save(page).click();

  await expect(page.getByText('Preferences saved.')).toBeVisible();
  await expect(revision(page)).toContainText('Profile revision 1');
  await expect(revision(page)).not.toContainText('unsaved');
  await expect(page.getByText("your tenant's defaults apply")).toHaveCount(0);
  await expect(save(page)).toBeDisabled();
  expect(mock.log.patches).toEqual([
    {
      write: { default_scope: 'user', default_weight: 0.45 },
      behavior: {
        template: 'conservative',
        include: ['preferences', 'project_decisions'],
        exclude: ['credentials', 'personal_data', 'health', 'customer_data'],
        custom_exclude: ['my salary'],
        confirmation: 'always',
        cadence: 'explicit',
        update: 'ask',
      },
    },
  ]);
  expectClean(bff, errors);
});

test('a changed template becomes custom, the previous revision can be restored, and Discard drops edits', async ({ page }) => {
  const mock = createPreferencesMock('user', { saved: true });
  const bff = await mockBff(page, 'user', undefined, [mock.fixture]);
  const errors = watch(page);
  await page.goto('/#/preferences');
  await expect(revision(page)).toContainText('Profile revision 1');
  await expect(page.getByRole('button', { name: /Revert to revision/ })).toHaveCount(0);

  await page.getByLabel('Confirm before saving').selectOption('never');
  await expect(page.getByText('Custom — changed from a template.')).toBeVisible();
  await expect(page.getByRole('radio', { name: /Balanced/ })).not.toBeChecked();
  await save(page).click();
  await expect(revision(page)).toContainText('Profile revision 2');
  await expect(page.getByText('Custom — changed from a template.')).toBeVisible();

  await page.getByRole('button', { name: 'Revert to revision 1' }).click();
  await expect(page.getByLabel('Confirm before saving')).toHaveValue('sensitive');
  await expect(page.getByRole('radio', { name: /Balanced/ })).toBeChecked();
  await page.getByRole('button', { name: 'Discard' }).click();
  await expect(page.getByLabel('Confirm before saving')).toHaveValue('never');
  await expect(save(page)).toBeDisabled();
  expect(mock.log.patches).toHaveLength(1);
  expectClean(bff, errors);
});

test('the page says which never-store choices are applied to agents, and limits topics to twenty', async ({ page }) => {
  const bff = await mockBff(page, 'user');
  const errors = watch(page);
  await page.goto('/#/preferences');
  const label = (name: string) => page.locator('.checkgrid label', { hasText: name });
  await expect(label('Personal data').getByText('Applied')).toBeVisible();
  await expect(label('Credentials and secrets').getByText('Applied')).toHaveCount(0);
  await expect(label('Health information').getByText('Applied')).toHaveCount(0);
  await expect(page.getByRole('heading', { name: /Topics to never store/ }).getByText('Applied')).toBeVisible();
  await expect(page.getByText('Credentials are blocked for everyone')).toBeVisible();

  const input = page.getByLabel('Add a topic to never store');
  for (let i = 1; i <= 20; i += 1) {
    await input.fill(`topic ${i}`);
    await input.press('Enter');
  }
  await expect(page.locator('.chip')).toHaveCount(20);
  await expect(input).toBeDisabled();
  await page.getByRole('button', { name: 'Remove topic 7' }).click();
  await expect(input).toBeEnabled();
  expectClean(bff, errors);
});

test('Dreaming opt-out saves on its own; a refused save keeps the edits and says why', async ({ page }) => {
  let refuse = true;
  const bodies: unknown[] = [];
  page.on('request', (r) => {
    if (r.method() === 'PATCH' && r.url().endsWith('/api/me/prefs')) bodies.push(r.postDataJSON());
  });
  const bff = await mockBff(page, 'user', (key, payload) =>
    key === 'PATCH /api/me/prefs' && refuse ? reply(422, { detail: 'write.default_weight must be a number from 0 to 1' }) : payload,
  );
  const errors = watch(page);
  await page.goto('/#/preferences');
  const dreaming = page.getByRole('switch', { name: "Turn my agents' conversations into memories" });
  await expect(dreaming).toHaveAttribute('aria-checked', 'true');
  await dreaming.click();
  await save(page).click();
  await expect(page.getByText('write.default_weight must be a number from 0 to 1')).toBeVisible();
  await expect(dreaming).toHaveAttribute('aria-checked', 'false');
  await expect(save(page)).toBeEnabled();

  refuse = false;
  await save(page).click();
  await expect(page.getByText('Preferences saved.')).toBeVisible();
  await expect(save(page)).toBeDisabled();
  expect(bodies).toEqual([{ dreaming: { enabled: false, fade_after_days: 30 } }, { dreaming: { enabled: false, fade_after_days: 30 } }]);
  expectClean(bff, errors);
});

test('Personal fade period is editable and persists through the preferences API', async ({ page }) => {
  const bff = await mockBff(page, 'user', (key, payload) =>
    key === 'GET /api/me' ? { ...(payload as object), labs: true } : payload,
  );
  const errors = watch(page);
  await page.goto('/#/preferences');
  const fade = page.getByRole('spinbutton', { name: 'Dreaming fade days' });
  await fade.fill('45');
  await save(page).click();
  await expect(save(page)).toBeDisabled();
  await page.reload();
  await expect(fade).toHaveValue('45');
  expectClean(bff, errors);
});

test('Your data offers the personal export and states what it holds', async ({ page }) => {
  const bff = await mockBff(page, 'user');
  const errors = watch(page);
  await page.goto('/#/preferences');
  await expect(page.getByText('12 personal memories belong to you and your agents')).toBeVisible();
  const download = page.getByRole('link', { name: 'Download my memories (JSONL)' });
  await expect(download).toHaveAttribute('href', '/api/me/export');
  await expect(download).toHaveAttribute('download', '');
  await expect(page.getByRole('link', { name: 'Browse my memories' })).toHaveAttribute('href', '#/memories?scope=user');
  await expect(page.locator('.dl').first()).toContainText('mchen');
  await expect(page.getByText('Always off')).toBeVisible();
  expectClean(bff, errors);
});

test('the bell shows unread notifications, marks them read up to the newest one shown, and links to each', async ({ page }) => {
  const mock = createPreferencesMock('user', { seenMinutesAgo: 120 });
  const bff = await mockBff(page, 'user', undefined, [mock.fixture]);
  const errors = watch(page);
  await page.goto('/#/overview');
  const bell = page.getByRole('button', { name: /^Notifications/ });
  await expect(bell).toHaveAccessibleName('Notifications, 2 new');
  await bell.click();
  const items = page.locator('.notif-i');
  await expect(items).toHaveCount(3);
  await expect(items.nth(0)).toContainText('Your restore request was rejected');
  await expect(items.nth(0)).toHaveClass(/unread/);
  await expect(items.nth(1)).toContainText('Incident reference: INC-42.');
  await expect(items.nth(2)).not.toHaveClass(/unread/);
  await expect(bell).toHaveAccessibleName('Notifications');
  expect(mock.log.reads).toEqual([minutesAgo(5)]);

  await items.nth(1).click();
  await expect(page).toHaveURL(/#\/memory\/11111111-1111-4111-8111-111111111111$/);
  expectClean(bff, errors);
});

test('admins get the bell and the review queue link but no preferences', async ({ page }) => {
  const bff = await mockBff(page, 'admin');
  const errors = watch(page);
  await page.goto('/#/overview');
  expect(await menu(page)).not.toContain('Preferences & privacy');
  const bell = page.getByRole('button', { name: /^Notifications/ });
  await expect(bell).toHaveAccessibleName('Notifications, 1 new');
  await bell.click();
  await expect(page.locator('.notif-i')).toHaveText([/Your hard delete request was approved/]);
  await expect(page.locator('.notif-h').getByRole('link', { name: 'Review queue' })).toBeVisible();
  await page.keyboard.press('Escape');
  await page.getByRole('button', { name: /account menu/ }).click();
  await expect(page.locator('.mast').getByRole('link', { name: 'Preferences & privacy' })).toHaveCount(0);
  await page.goto('/#/preferences');
  await expect(page.getByText('Not available to platform admins')).toBeVisible();
  expect(bff.calls.filter((c) => c.includes('/api/me/prefs'))).toEqual([]);
  expectClean(bff, errors);
});
