/**
 * Playwright Test Fixtures
 *
 * Custom fixtures for map component testing
 */

import { test as base, expect, Page, Locator } from '@playwright/test'

/**
 * Map page object for interacting with ArcGIS SceneView
 */
export class MapPage {
  readonly page: Page
  readonly sceneView: Locator
  readonly legend: Locator
  readonly loadingOverlay: Locator

  constructor(page: Page) {
    this.page = page
    this.sceneView = page.locator('arcgis-scene')
    this.legend = page.locator('arcgis-legend')
    this.loadingOverlay = page.locator('[data-testid="map-loading"]')
  }

  /**
   * Wait for the map to fully load
   */
  async waitForMapLoad(timeout = 30000): Promise<void> {
    // Wait for the arcgis-scene element to be visible
    await this.sceneView.waitFor({ state: 'visible', timeout })

    // Wait for WebGL context to be ready
    await this.page.waitForFunction(
      () => {
        const scene = document.querySelector('arcgis-scene')
        // @ts-ignore - accessing custom element property
        return scene && scene.view && scene.view.ready
      },
      { timeout }
    )
  }

  /**
   * Get the current camera position
   */
  async getCameraPosition(): Promise<{ latitude: number; longitude: number; zoom: number } | null> {
    return await this.page.evaluate(() => {
      const scene = document.querySelector('arcgis-scene')
      // @ts-ignore
      if (scene && scene.view && scene.view.camera) {
        // @ts-ignore
        const camera = scene.view.camera
        return {
          latitude: camera.position.latitude,
          longitude: camera.position.longitude,
          zoom: camera.position.z,
        }
      }
      return null
    })
  }

  /**
   * Check if a feature layer is loaded
   */
  async hasFeatureLayer(layerTitle: string): Promise<boolean> {
    return await this.page.evaluate((title) => {
      const scene = document.querySelector('arcgis-scene')
      // @ts-ignore
      if (scene && scene.view && scene.view.map) {
        // @ts-ignore
        const layers = scene.view.map.layers
        return layers.some((layer: { title: string }) => layer.title === title)
      }
      return false
    }, layerTitle)
  }

  /**
   * Get the count of visible features
   */
  async getVisibleFeatureCount(): Promise<number> {
    return await this.page.evaluate(() => {
      const scene = document.querySelector('arcgis-scene')
      // @ts-ignore
      if (scene && scene.view && scene.view.map) {
        // @ts-ignore
        const layers = scene.view.map.layers.filter(
          (l: { type: string }) => l.type === 'feature' || l.type === 'graphics'
        )
        let count = 0
        for (const layer of layers) {
          // @ts-ignore
          if (layer.source && layer.source.length) {
            // @ts-ignore
            count += layer.source.length
          }
        }
        return count
      }
      return 0
    })
  }

  /**
   * Take a screenshot of the map area
   */
  async screenshotMap(name: string): Promise<Buffer> {
    return await this.sceneView.screenshot({ path: `test-results/screenshots/${name}.png` })
  }
}

/**
 * Agent interface page object
 */
export class AgentPage {
  readonly page: Page
  readonly chatInput: Locator
  readonly sendButton: Locator
  readonly narrationPanel: Locator
  readonly connectionStatus: Locator
  readonly voiceButton: Locator

  constructor(page: Page) {
    this.page = page
    this.chatInput = page.locator('[data-testid="chat-input"], input[placeholder*="mensaje"], textarea')
    this.sendButton = page.locator('[data-testid="send-button"], button[type="submit"]')
    this.narrationPanel = page.locator('[data-testid="narration-panel"], .narration-panel')
    this.connectionStatus = page.locator('[data-testid="connection-status"]')
    this.voiceButton = page.locator('[data-testid="voice-button"]')
  }

  /**
   * Send a message to the agent
   */
  async sendMessage(message: string): Promise<void> {
    await this.chatInput.fill(message)
    await this.sendButton.click()
  }

  /**
   * Wait for agent response
   */
  async waitForResponse(timeout = 30000): Promise<string> {
    // Wait for narration panel to update
    await this.page.waitForFunction(
      () => {
        const panel = document.querySelector('[data-testid="narration-panel"], .narration-panel')
        return panel && panel.textContent && panel.textContent.length > 0
      },
      { timeout }
    )

    return await this.narrationPanel.textContent() || ''
  }

  /**
   * Check if WebSocket is connected
   */
  async isConnected(): Promise<boolean> {
    // Check for connection indicator or try to access store state
    const statusText = await this.connectionStatus.textContent().catch(() => null)
    if (statusText) {
      return statusText.toLowerCase().includes('connected') ||
             statusText.toLowerCase().includes('conectado')
    }

    // Fallback: check WebSocket state via page evaluation
    return await this.page.evaluate(() => {
      // @ts-ignore - accessing global store
      const store = window.__AGENT_STORE__
      return store ? store.getState().isConnected : false
    }).catch(() => false)
  }
}

/**
 * Auth page object
 */
export class AuthPage {
  readonly page: Page
  readonly loginButton: Locator
  readonly logoutButton: Locator
  readonly userMenu: Locator
  readonly mapSelector: Locator

  constructor(page: Page) {
    this.page = page
    this.loginButton = page.locator('[data-testid="login-button"], button:has-text("Iniciar")')
    this.logoutButton = page.locator('[data-testid="logout-button"], button:has-text("Cerrar")')
    this.userMenu = page.locator('[data-testid="user-menu"]')
    this.mapSelector = page.locator('[data-testid="map-selector"]')
  }

  /**
   * Check if user is authenticated
   */
  async isAuthenticated(): Promise<boolean> {
    // User menu visible means authenticated
    return await this.userMenu.isVisible().catch(() => false)
  }

  /**
   * Select a map from the selector
   */
  async selectMap(mapName: string): Promise<void> {
    await this.mapSelector.click()
    await this.page.locator(`text=${mapName}`).first().click()
  }
}

/**
 * Extended test fixture with page objects
 */
export const test = base.extend<{
  mapPage: MapPage
  agentPage: AgentPage
  authPage: AuthPage
}>({
  mapPage: async ({ page }, use) => {
    await use(new MapPage(page))
  },
  agentPage: async ({ page }, use) => {
    await use(new AgentPage(page))
  },
  authPage: async ({ page }, use) => {
    await use(new AuthPage(page))
  },
})

export { expect }
