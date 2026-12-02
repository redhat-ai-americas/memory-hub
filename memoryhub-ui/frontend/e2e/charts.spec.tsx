import { expect, test } from '@playwright/test';
import React from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { PieChart } from '../src/components/charts';

test('pie chart renders an empty state without invalid SVG coordinates', () => {
  for (const slices of [[], [
    { key: 'user', label: 'User', value: 0 },
    { key: 'project', label: 'Project', value: 0 },
  ]]) {
    const markup = renderToStaticMarkup(<PieChart slices={slices} label="Memory scopes" />);
    expect(markup).toContain('aria-label="Memory scopes: no data"');
    expect(markup).toContain('No data');
    expect(markup).not.toMatch(/NaN|Infinity|<path/);
  }

  const populated = renderToStaticMarkup(<PieChart slices={[
    { key: 'user', label: 'User', value: 2 },
    { key: 'project', label: 'Project', value: 1 },
  ]} label="Memory scopes" />);
  expect(populated).toContain('<path');
  expect(populated).not.toMatch(/NaN|Infinity/);
});
