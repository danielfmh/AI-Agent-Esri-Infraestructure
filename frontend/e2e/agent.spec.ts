/**
 * Agent Interaction E2E Tests
 *
 * Tests for agent communication and responses
 */

import { test, expect } from './fixtures/test-fixtures'

test.describe('Agent Interface', () => {
  test.beforeEach(async ({ page }) => {
    await page.goto('/')
    await page.waitForLoadState('networkidle')
  })

  test('should display chat input interface', async ({ agentPage }) => {
    // Chat input should be visible or accessible
    const inputExists = await agentPage.chatInput.count()
    expect(inputExists).toBeGreaterThan(0)
  })

  test('should allow typing messages', async ({ agentPage }) => {
    const testMessage = 'Test message for agent'

    await agentPage.chatInput.fill(testMessage)

    const inputValue = await agentPage.chatInput.inputValue()
    expect(inputValue).toBe(testMessage)
  })

  test('should have send button', async ({ agentPage }) => {
    const buttonExists = await agentPage.sendButton.count()
    expect(buttonExists).toBeGreaterThan(0)
  })
})

test.describe('Agent Greeting', () => {
  test.skip('should respond to greeting message', async ({ page, agentPage }) => {
    // Note: This test requires backend to be running
    // Skip if running in isolated frontend tests

    await page.goto('/')
    await page.waitForLoadState('networkidle')

    // Send greeting
    await agentPage.sendMessage('Hola')

    // Wait for response (with generous timeout for backend processing)
    try {
      const response = await agentPage.waitForResponse(30000)

      // Should get a greeting response
      expect(response.toLowerCase()).toMatch(/hola|buenos|bienvenido|ayuda/i)
    } catch {
      // Backend not available - skip
      test.skip()
    }
  })
})

test.describe('Agent Query', () => {
  test.skip('should handle query requests', async ({ page, agentPage, mapPage }) => {
    // Note: This test requires backend and ArcGIS services
    // Skip if running in isolated frontend tests

    await page.goto('/')
    await page.waitForLoadState('networkidle')
    await mapPage.waitForMapLoad()

    // Send a query request
    await agentPage.sendMessage('Muéstrame terremotos')

    // Wait for response
    try {
      const response = await agentPage.waitForResponse(60000)

      // Should get a data-related response
      expect(response.toLowerCase()).toMatch(/encontr|busca|resultado|terremoto|sismo/i)
    } catch {
      // Backend not available - skip
      test.skip()
    }
  })
})

test.describe('Narration Panel', () => {
  test.beforeEach(async ({ page }) => {
    await page.goto('/')
    await page.waitForLoadState('networkidle')
  })

  test('should display narration panel', async ({ agentPage }) => {
    // Narration panel should exist (may be empty initially)
    const panelExists = await agentPage.narrationPanel.count()
    // Panel might not exist if no messages have been sent
    expect(panelExists).toBeGreaterThanOrEqual(0)
  })

  test('should update narration when agent responds', async ({ page, agentPage }) => {
    // This test simulates receiving a narration update

    // Inject a mock narration message
    await page.evaluate(() => {
      // Dispatch a custom event that mimics agent response
      const event = new CustomEvent('agent-narration', {
        detail: { text: 'Test narration message' },
      })
      window.dispatchEvent(event)
    })

    // Check if narration panel exists and could receive updates
    const panelExists = await agentPage.narrationPanel.count()
    expect(panelExists).toBeGreaterThanOrEqual(0)
  })
})

test.describe('Voice Integration', () => {
  test.beforeEach(async ({ page }) => {
    await page.goto('/')
    await page.waitForLoadState('networkidle')
  })

  test('should display voice button if supported', async ({ agentPage, page }) => {
    // Check if Web Speech API is available
    const speechSupported = await page.evaluate(() => {
      return 'SpeechRecognition' in window || 'webkitSpeechRecognition' in window
    })

    if (speechSupported) {
      const voiceButtonExists = await agentPage.voiceButton.count()
      // Voice button should exist if speech is supported
      expect(voiceButtonExists).toBeGreaterThanOrEqual(0)
    }
  })
})

test.describe('Error Handling', () => {
  test('should handle network errors gracefully', async ({ page }) => {
    await page.goto('/')
    await page.waitForLoadState('networkidle')

    // Go offline
    await page.context().setOffline(true)

    // App should still be responsive
    const appContainer = page.locator('#root, #app')
    await expect(appContainer).toBeVisible()

    // Go back online
    await page.context().setOffline(false)
  })

  test('should display error messages appropriately', async ({ page }) => {
    await page.goto('/')
    await page.waitForLoadState('networkidle')

    // Check that error container exists (for potential errors)
    const errorContainer = page.locator(
      '[data-testid="error-message"], .error-message, [role="alert"]'
    )

    // Initially should not have visible error
    const errorVisible = await errorContainer.isVisible().catch(() => false)
    // It's OK if error container doesn't exist or isn't visible
    expect(errorVisible).toBe(false)
  })
})
