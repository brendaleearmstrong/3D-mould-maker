import { expect, test } from '@playwright/test';
import fs from 'node:fs';
import path from 'node:path';

const CAT = path.resolve('examples/example-cat.jpg');

test('a child builds, resizes, uploads a drawing and downloads a mould — all on this machine', async ({ page }) => {
  const outside = [];
  page.on('request', r => { const u = new URL(r.url()); if (!['localhost', '127.0.0.1'].includes(u.hostname)) outside.push(r.url()); });
  const errors = [];
  page.on('pageerror', e => errors.push(String(e)));

  await page.goto('/');
  await expect(page.getByRole('heading', { name: 'Squishie Lab' })).toBeVisible();

  // The starter ball gets a mould straight away.
  const facts = page.getByTestId('facts');
  await expect(facts).toContainText('Watertight, both halves checked', { timeout: 30_000 });
  const measure = page.getByTestId('measure');
  await expect(measure).toContainText('60 × 60 × 60 mm');

  // Changing the size remakes the mould with the new size (no button to press).
  await page.getByLabel('Squishie size').fill('90');
  await expect(measure).toContainText('90 × 90 × 90 mm', { timeout: 30_000 });

  // Build: add a shape and press it in, then stretch the body.
  await page.getByRole('button', { name: '+ Add a shape' }).click();
  await expect(page.getByTestId('piece')).toHaveCount(2);
  await page.getByTestId('piece').nth(1).getByText('Press in').click();
  await page.getByTestId('piece').first().getByLabel('Wide').fill('1.2');
  await expect(facts).toContainText('Watertight', { timeout: 30_000 });

  // Upload the cat drawing.
  await page.getByTestId('drawing-input').setInputFiles(CAT);
  await expect(page.getByText('Your drawing')).toBeVisible({ timeout: 30_000 });
  await expect(page.getByText(/Found the outline and \d+ lines inside it/)).toBeVisible();
  await expect(facts).toContainText('Watertight, both halves checked', { timeout: 30_000 });

  // Look at the mould, opened.
  await page.getByRole('button', { name: 'Mould', exact: true }).click();
  await page.getByLabel('Open the mould').fill('0.6');
  await page.waitForTimeout(1500);
  await page.screenshot({ path: 'docs/lab-screenshot.png' });

  // Download the top half: a real binary STL.
  const [dl] = await Promise.all([page.waitForEvent('download'), page.getByTestId('dl-top').click()]);
  const file = await dl.path();
  const buf = fs.readFileSync(file);
  const triangles = buf.readUInt32LE(80);
  expect(buf.length).toBe(84 + triangles * 50);
  expect(triangles).toBeGreaterThan(1000);

  expect(outside, 'the lab must not contact anything outside this machine').toEqual([]);
  expect(errors).toEqual([]);
});

test('a size too big for the printer says the largest that fits', async ({ page }) => {
  await page.goto('/');
  await expect(page.getByTestId('facts')).toContainText('Watertight', { timeout: 30_000 });
  await page.getByLabel('Squishie size').fill('200');
  await expect(page.getByRole('alert')).toContainText(/largest size that fits is \d+ mm/, { timeout: 30_000 });
});
