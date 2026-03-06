/**
 * Application E2E Tests
 *
 * Basic tests for application loading and core functionality
 */

import { test, expect } from './fixtures/test-fixtures'

test.describe('Application Loading', () => {
  test('should load the application successfully', async ({ page }) => {
    await page.goto('/')

    // Check that the page has loaded
    await expect(page).toHaveTitle(/Agente|Geoespacial|Map/i)

    // Check that main app container exists
    const appContainer = page.locator('#root, #app, [data-testid="app-container"]')
    await expect(appContainer).toBeVisible()
  })

  test('should display the main layout components', async ({ page }) => {
    await page.goto('/')

    // Wait for initial render
    await page.waitForLoadState('domcontentloaded')

    // Check for map component
    const mapComponent = page.locator('arcgis-scene, [data-testid="map-container"]')
    await expect(mapComponent).toBeVisible({ timeout: 10000 })
  })

  test('should have no console errors on load', async ({ page }) => {
    const consoleErrors: string[] = []

    page.on('console', (msg) => {
      if (msg.type() === 'error') {
        consoleErrors.push(msg.text())
      }
    })

    await page.goto('/')
    await page.waitForLoadState('networkidle')

    // Filter out known acceptable errors (e.g., WebGL warnings on some systems)
    const criticalErrors = consoleErrors.filter(
      (error) =>
        !error.includes('WebGL') &&
        !error.includes('GPU') &&
        !error.includes('favicon')
    )

    expect(criticalErrors).toHaveLength(0)
  })
})

test.describe('Responsive Layout', () => {
  test('should display correctly on desktop', async ({ page }) => {
    await page.setViewportSize({ width: 1920, height: 1080 })
    await page.goto('/')

    // Map should be visible
    const map = page.locator('arcgis-scene')
    await expect(map).toBeVisible({ timeout: 15000 })
  })

  test('should display correctly on tablet', async ({ page }) => {
    await page.setViewportSize({ width: 768, height: 1024 })
    await page.goto('/')

    // App should still be functional
    const appContainer = page.locator('#root, #app')
    await expect(appContainer).toBeVisible()
  })

  test('should display correctly on mobile', async ({ page }) => {
    await page.setViewportSize({ width: 375, height: 667 })
    await page.goto('/')

    // App should still be functional
    const appContainer = page.locator('#root, #app')
    await expect(appContainer).toBeVisible()
  })
})
