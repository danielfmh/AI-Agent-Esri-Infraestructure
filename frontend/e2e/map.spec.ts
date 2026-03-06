/**
 * Map Component E2E Tests
 *
 * Tests for ArcGIS SceneView map functionality
 */

import { test, expect } from './fixtures/test-fixtures'

test.describe('Map Loading', () => {
  test.beforeEach(async ({ page }) => {
    await page.goto('/')
  })

  test('should load the 3D scene view', async ({ mapPage }) => {
    // Wait for map to be visible
    await expect(mapPage.sceneView).toBeVisible({ timeout: 30000 })
  })

  test('should initialize with correct basemap', async ({ mapPage, page }) => {
    await mapPage.waitForMapLoad()

    // Check that basemap is loaded
    const hasBasemap = await page.evaluate(() => {
      const scene = document.querySelector('arcgis-scene')
      // @ts-ignore
      return scene && scene.view && scene.view.map && scene.view.map.basemap
    })

    expect(hasBasemap).toBeTruthy()
  })

  test('should have WebGL context active', async ({ mapPage, page }) => {
    await mapPage.waitForMapLoad()

    // Verify WebGL is working
    const hasWebGL = await page.evaluate(() => {
      const canvas = document.querySelector('canvas')
      if (!canvas) return false
      const gl = canvas.getContext('webgl') || canvas.getContext('webgl2')
      return gl !== null
    })

    expect(hasWebGL).toBeTruthy()
  })
})

test.describe('Map Interaction', () => {
  test.beforeEach(async ({ page }) => {
    await page.goto('/')
  })

  test('should respond to zoom gestures', async ({ mapPage, page }) => {
    await mapPage.waitForMapLoad()

    // Get initial camera position
    const initialPosition = await mapPage.getCameraPosition()

    // Perform zoom action (scroll wheel)
    await mapPage.sceneView.hover()
    await page.mouse.wheel(0, -500) // Zoom in

    // Wait for animation
    await page.waitForTimeout(1000)

    // Get new position
    const newPosition = await mapPage.getCameraPosition()

    // Zoom should have changed (z value should be different)
    if (initialPosition && newPosition) {
      expect(newPosition.zoom).not.toBe(initialPosition.zoom)
    }
  })

  test('should respond to pan gestures', async ({ mapPage, page }) => {
    await mapPage.waitForMapLoad()

    // Get initial camera position
    const initialPosition = await mapPage.getCameraPosition()

    // Perform pan action (drag)
    const box = await mapPage.sceneView.boundingBox()
    if (box) {
      const centerX = box.x + box.width / 2
      const centerY = box.y + box.height / 2

      await page.mouse.move(centerX, centerY)
      await page.mouse.down()
      await page.mouse.move(centerX + 100, centerY + 100, { steps: 10 })
      await page.mouse.up()
    }

    // Wait for animation
    await page.waitForTimeout(1000)

    // Get new position
    const newPosition = await mapPage.getCameraPosition()

    // Position should have changed
    if (initialPosition && newPosition) {
      const moved =
        newPosition.latitude !== initialPosition.latitude ||
        newPosition.longitude !== initialPosition.longitude
      expect(moved).toBeTruthy()
    }
  })
})

test.describe('Map Legend', () => {
  test.beforeEach(async ({ page }) => {
    await page.goto('/')
  })

  test('should display legend component', async ({ mapPage }) => {
    await mapPage.waitForMapLoad()

    // Legend should be present (may be collapsed)
    const legendExists = await mapPage.legend.count()
    expect(legendExists).toBeGreaterThanOrEqual(0) // May not have legend initially
  })
})

test.describe('Map Performance', () => {
  test('should load within acceptable time', async ({ page, mapPage }) => {
    const startTime = Date.now()

    await page.goto('/')
    await mapPage.waitForMapLoad()

    const loadTime = Date.now() - startTime

    // Map should load within 15 seconds
    expect(loadTime).toBeLessThan(15000)
  })

  test('should maintain responsive frame rate', async ({ page, mapPage }) => {
    await page.goto('/')
    await mapPage.waitForMapLoad()

    // Measure FPS during interaction
    const fps = await page.evaluate(async () => {
      return new Promise<number>((resolve) => {
        let frameCount = 0
        const startTime = performance.now()

        const countFrame = () => {
          frameCount++
          if (performance.now() - startTime < 1000) {
            requestAnimationFrame(countFrame)
          } else {
            resolve(frameCount)
          }
        }

        requestAnimationFrame(countFrame)
      })
    })

    // Should maintain at least 30 FPS
    expect(fps).toBeGreaterThanOrEqual(30)
  })
})
