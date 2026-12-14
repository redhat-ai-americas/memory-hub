import { expect, test, type Page } from '@playwright/test';
import { mockBff, type MockedBff } from './fixtures';
import { SEARCH_TOTAL, searchHealthDown, searchHitId, searchResponse } from './search.fixtures';

/* Search playground (#714) on the POST /api/search and GET /api/search/health contract. */

const watch = (page: Page) => {
  const errors: string[] = [];
  page.on('pageerror', (e) => errors.push(e.stack || e.message));
  return errors;
};

const expectClean = (bff: MockedBff, errors: string[]) => {
  expect(bff.unknown, `calls to endpoints the BFF does not serve:\n${bff.unknown.join('\n')}`).toEqual([]);
  expect(errors, errors.join('\n')).toEqual([]);
};

const searchBodies = (page: Page) => {
  const bodies: Record<string, unknown>[] = [];
  page.on('request', (r) => {
    if (r.method() === 'POST' && new URL(r.url()).pathname === '/api/search') bodies.push(r.postDataJSON());
  });
  return bodies;
};

const runSearch = async (page: Page, query = 'lighthouse') => {
  await page.getByLabel('Query', { exact: true }).fill(query);
  await page.getByRole('button', { name: 'Run search' }).click();
  await expect(page.getByRole('heading', { name: /Pipeline/ })).toBeVisible();
};

test('user: filters and ranking options reach the BFF as search_memory options', async ({ page }) => {
  const bff = await mockBff(page, 'user');
  const errors = watch(page);
  const bodies = searchBodies(page);
  await page.goto('/#/search');
  await expect(page.getByText('No reranker is configured on this deployment', { exact: false })).toBeVisible();
  await page.getByLabel('Scope').selectOption('project');
  await page.getByLabel('Content type').selectOption('knowledge');
  await page.getByLabel('Domains').fill('robotics, firmware');
  await page.getByLabel('Entities').fill('Atlas gripper');
  await page.getByLabel('Temporal status').selectOption('expiring_soon');
  await page.getByLabel('Exclude source').fill('dreaming');
  await page.getByLabel('Use the keyword signal').uncheck();
  await page.getByLabel('Cross-encoder rerank').uncheck();
  await page.getByLabel('Graph depth · 0').fill('2');
  await page.getByLabel('Retrieval unit').selectOption('chunks');
  await page.getByLabel('Max results per page').fill('5');
  await runSearch(page);
  expect(bodies.at(-1)).toMatchObject({
    query: 'lighthouse',
    scope: 'project',
    content_type: 'knowledge',
    domains: ['robotics', 'firmware'],
    entities: ['Atlas gripper'],
    temporal_status: 'expiring_soon',
    exclude_source: 'dreaming',
    disabled_signals: ['keyword'],
    rerank: false,
    graph_depth: 2,
    retrieval_unit: 'chunks',
    max_results: 5,
    offset: 0,
    mode: 'full',
    max_response_tokens: 4000,
    weight_threshold: 0,
  });
  expect(bodies.at(-1)).not.toHaveProperty('source');
  await expect(page.locator('.res')).toHaveCount(5);
  await expect(page.getByText('rerank off')).toBeVisible();
  await expect(page.getByText('disabled: keyword, reranker')).toBeVisible();
  expectClean(bff, errors);
});

test('user: ranking explain shows each result’s signals and where the rest were cut', async ({ page }) => {
  const bff = await mockBff(page, 'user');
  const errors = watch(page);
  const bodies = searchBodies(page);
  await page.goto('/#/search');
  await runSearch(page);
  const first = page.locator('.res').first();
  await expect(first.getByText('ranked by query')).toBeVisible();
  await expect(first.locator('.sig-legend')).toContainText('Query #1');
  await expect(first.locator('.sig-legend')).toContainText(`Keyword #${SEARCH_TOTAL}`);
  await expect(page.getByText('weights query 0.85 · keyword 0.15')).toBeVisible();
  await expect(page.locator('.fstep')).toHaveCount(7);
  await expect(page.locator('.fstep').filter({ hasText: 'Within the retrieval cut' })).toContainText('−2');

  // "Why didn't it come back?" asks the BFF for the picked memory and shows its stage.
  await page.route('**/api/memories/browse**', (route) =>
    route.fulfill({
      json: { items: [{ id: searchHitId(SEARCH_TOTAL), stub: `Lighthouse note ${SEARCH_TOTAL}`, scope: 'project', scope_id: 'atlas-planner', owner_id: 'atlas-planner', weight: 0.35, version: 1, created_at: '2026-11-18T12:00:00Z', updated_at: '2026-11-18T12:00:00Z' }], total: 1, page: 1, per_page: 20 },
    }),
  );
  await page.getByRole('button', { name: 'Pick a memory' }).click();
  await page.getByRole('dialog').getByText(`Lighthouse note ${SEARCH_TOTAL}`).first().click();
  await expect(page.locator('.why')).toContainText('Below max results');
  await expect(page.locator('.why')).toContainText(`Ranked ${SEARCH_TOTAL}; retrieval keeps the top 10`);
  expect(bodies.at(-1)).toMatchObject({ explain: [searchHitId(SEARCH_TOTAL)] });
  expectClean(bff, errors);
});

test('user: pages move by offset and keep one ranking', async ({ page }) => {
  const bff = await mockBff(page, 'user');
  const errors = watch(page);
  const bodies = searchBodies(page);
  await page.goto('/#/search');
  await runSearch(page);
  await expect(page.getByText(`Ranks 1–10 of ${SEARCH_TOTAL} matching`)).toBeVisible();
  await expect(page.getByRole('button', { name: 'Previous page' })).toBeDisabled();
  await page.getByRole('button', { name: 'Next page' }).click();
  await expect(page.getByText(`Ranks 11–${SEARCH_TOTAL} of ${SEARCH_TOTAL} matching`)).toBeVisible();
  expect(bodies.at(-1)).toMatchObject({ offset: 10, max_results: 10 });
  await expect(page.locator('.res .rk').first()).toHaveText('11');
  await expect(page.getByRole('button', { name: 'Next page' })).toBeDisabled();
  // Changing the form does not change the page being browsed until the search runs again.
  await page.getByLabel('Query', { exact: true }).fill('something else');
  await page.getByRole('button', { name: 'Previous page' }).click();
  expect(bodies.at(-1)).toMatchObject({ offset: 0, query: 'lighthouse' });
  expectClean(bff, errors);
});

test('user: the token budget and weight threshold deliver stubs, never drop results', async ({ page }) => {
  const bff = await mockBff(page, 'user');
  const errors = watch(page);
  await page.goto('/#/search');
  await page.getByLabel('Max response tokens').fill('70');
  await runSearch(page);
  // Two full results fit; the rest are stubs, folded after rank 5 as an agent's context reads them.
  await expect(page.locator('.res')).toHaveCount(5);
  await expect(page.getByText('+ 5 stub results', { exact: false })).toBeVisible();
  await page.getByRole('button', { name: 'show' }).click();
  await expect(page.locator('.res')).toHaveCount(10);
  await expect(page.getByText('stub · token budget')).toHaveCount(8);
  await expect(page.locator('.fstep').filter({ hasText: 'Within max_response_tokens' })).toContainText('8 as stub');
  await expect(page.getByText('of 70 budget')).toBeVisible();

  await page.getByRole('button', { name: 'index' }).click();
  await page.getByRole('button', { name: 'Run search' }).click();
  await expect(page.getByText('stub · index mode')).toHaveCount(5);

  await page.getByRole('button', { name: 'full', exact: true }).click();
  await page.getByLabel('Max response tokens').fill('4000');
  await page.getByLabel('Weight threshold · 0.00').fill('60');
  await page.getByRole('button', { name: 'Run search' }).click();
  await page.getByRole('button', { name: 'show' }).click();
  // Ranks 8–10 weigh 0.55, 0.50 and 0.45.
  await expect(page.getByText('stub · below weight')).toHaveCount(3);

  await page.getByRole('button', { name: 'full_only' }).click();
  await expect(page.getByLabel('Max response tokens')).toBeDisabled();
  await page.getByRole('button', { name: 'Run search' }).click();
  await expect(page.locator('.res').filter({ hasText: 'stub ·' })).toHaveCount(0);
  await expect(page.getByText('no budget')).toBeVisible();
  expectClean(bff, errors);
});

test('user: an embedding outage shows the health warning and the keyword fallback', async ({ page }) => {
  const bff = await mockBff(page, 'user', (key, payload) =>
    key === 'GET /api/search/health' ? searchHealthDown() : key === 'POST /api/search' ? searchResponse('mchen', { query: 'lighthouse' }, { retrieval: 'text' }) : payload,
  );
  const errors = watch(page);
  await page.goto('/#/search');
  await expect(page.getByText('Semantic search is unavailable.')).toBeVisible();
  await expect(page.getByText('The embedding service reports ConnectError.', { exact: false })).toBeVisible();
  await runSearch(page);
  await expect(page.getByText('Keyword fallback.')).toBeVisible();
  await expect(page.getByText('embedding service unavailable: ConnectError', { exact: false })).toBeVisible();
  await expect(page.getByText('keyword ranking')).toBeVisible();
  expectClean(bff, errors);
});

test('user: the equivalent MCP and SDK calls come from the BFF', async ({ page }) => {
  const bff = await mockBff(page, 'user');
  const errors = watch(page);
  await page.goto('/#/search');
  await expect(page.getByRole('button', { name: 'Copy as MCP call' })).toBeDisabled();
  await page.getByLabel('Graph depth · 0').fill('2');
  await page.getByLabel('Project context').fill('atlas-planner');
  await runSearch(page);
  const code = page.locator('pre.dark');
  await expect(code).toContainText('search_memory(query="lighthouse", owner_id=""');
  await expect(code).toContainText('project_id="atlas-planner"');
  await expect(code).toContainText('graph_depth=2');
  await page.getByRole('button', { name: 'SDK', exact: true }).click();
  await expect(code).toContainText('await client.search("lighthouse"');
  await expect(page.getByText('The SDK does not accept graph_depth', { exact: false })).toBeVisible();
  await expect(page.getByRole('button', { name: 'Copy as MCP call' })).toBeEnabled();
  expectClean(bff, errors);
});

test('user: nested branches show under their parent', async ({ page }) => {
  const bff = await mockBff(page, 'user');
  const errors = watch(page);
  await page.goto('/#/search');
  await page.getByLabel('Include branches').check();
  await runSearch(page);
  await expect(page.locator('.res').first().locator('.branch')).toContainText('Rationale for note 1');
  expectClean(bff, errors);
});

test('user: saved queries reopen the same Core search and can be linked from retrieval checks', async ({ page }) => {
  const bff = await mockBff(page, 'user');
  const errors = watch(page);
  const bodies = searchBodies(page);
  await page.goto('/#/search');
  await runSearch(page, 'lighthouse');
  await page.getByRole('button', { name: 'Saved queries' }).click();
  await page.getByRole('button', { name: 'Save current query…' }).click();
  await page.getByRole('dialog', { name: 'Save query' }).getByLabel('Name').fill('Lighthouse check');
  await page.getByRole('dialog', { name: 'Save query' }).getByRole('button', { name: 'Save', exact: true }).click();
  await expect(page.getByRole('status').filter({ hasText: 'Lighthouse check' })).toBeVisible();
  await page.getByLabel('Query', { exact: true }).fill('different query');
  await page.getByRole('button', { name: 'Saved queries' }).click();
  await page.getByRole('button', { name: 'Lighthouse check' }).click();
  await expect(page.getByLabel('Query', { exact: true })).toHaveValue('lighthouse');
  expect(bodies.at(-1)).toMatchObject({ query: 'lighthouse', offset: 0 });
  await page.goto('/#/search?saved=11111111-2222-4333-8444-000000000001');
  await expect(page.getByLabel('Query', { exact: true })).toHaveValue('lighthouse');
  expectClean(bff, errors);
});

test('Labs: a playground query creates one Knowledge context pack', async ({ page }) => {
  const bff = await mockBff(page, 'user', (key, payload) => key === 'GET /api/me' ? { ...(payload as object), labs: true } : payload);
  const errors = watch(page);
  await page.goto('/#/search');
  await runSearch(page, 'lighthouse');
  const created = page.waitForRequest((request) => request.method() === 'POST' && new URL(request.url()).pathname === '/api/context-packs');
  await page.getByRole('button', { name: 'Save as context pack' }).click();
  expect((await created).postDataJSON()).toMatchObject({
    name: 'lighthouse', queries: [{ query: 'lighthouse', max_results: 10, weight_threshold: 0 }], token_budget: 4000,
  });
  await expect(page.getByText('Context pack saved. Open it from Knowledge.')).toBeVisible();
  expectClean(bff, errors);
});

test('admin: no personal scope and no owner filter in the playground', async ({ page }) => {
  const bff = await mockBff(page, 'admin');
  const errors = watch(page);
  const bodies = searchBodies(page);
  await page.goto('/#/search');
  await expect(page.getByLabel('Written by (owner)')).toHaveCount(0);
  await expect(page.getByLabel('Scope').locator('option', { hasText: 'Personal' })).toHaveCount(0);
  await runSearch(page);
  expect(bodies.at(-1)).not.toHaveProperty('identity');
  expectClean(bff, errors);
});
