/**
 * Zustand store for agent state management
 */

import { create } from 'zustand'
import { devtools } from 'zustand/middleware'
import type {
  AgentAction,
  MarkerConfig,
  StatsConfig,
  VisualizationConfig,
  SpotlightData,
  ClarificationPayload,
  GPJobProgress
} from '../types/agent'

export interface ConversationMessage {
  role: 'user' | 'assistant'
  content: string
  timestamp: number
}

interface AgentState {
  // Connection state
  isConnected: boolean
  sessionId: string | null

  // Voice state
  isListening: boolean
  isSpeaking: boolean
  isProcessing: boolean
  processingStep: string | null

  // Content state
  narration: string
  markers: MarkerConfig[]
  stats: StatsConfig | null
  pendingActions: AgentAction[]

  // Conversation history
  conversationHistory: ConversationMessage[]

  // Visualization
  currentVisualization: VisualizationConfig | null

  // Spotlight state
  spotlightData: SpotlightData | null
  isSpotlightVisible: boolean

  // Clarification
  pendingClarification: ClarificationPayload | null

  // GP Job progress (Spatial Analysis)
  gpJobProgress: GPJobProgress | null

  // Error state
  error: string | null

  // Actions
  setConnected: (connected: boolean) => void
  setSessionId: (sessionId: string) => void
  setListening: (listening: boolean) => void
  setSpeaking: (speaking: boolean) => void
  setProcessing: (processing: boolean) => void
  setProcessingStep: (step: string | null) => void
  setNarration: (text: string) => void
  appendNarration: (text: string) => void
  addMarker: (marker: MarkerConfig) => void
  removeMarker: (markerId: string) => void
  clearMarkers: () => void
  setStats: (stats: StatsConfig | null) => void
  addAction: (action: AgentAction) => void
  setVisualization: (viz: VisualizationConfig | null) => void
  setSpotlightData: (data: SpotlightData | null) => void
  hideSpotlight: () => void
  setPendingClarification: (clarification: ClarificationPayload | null) => void
  setGPJobProgress: (progress: GPJobProgress | null) => void
  setError: (error: string | null) => void
  addUserMessage: (content: string) => void
  addAssistantMessage: (content: string) => void
  clearConversationHistory: () => void
  reset: () => void
}

const initialState = {
  isConnected: false,
  sessionId: null,
  isListening: false,
  isSpeaking: false,
  isProcessing: false,
  processingStep: null,
  narration: '',
  markers: [],
  stats: null,
  pendingActions: [],
  conversationHistory: [] as ConversationMessage[],
  currentVisualization: null,
  spotlightData: null as SpotlightData | null,
  isSpotlightVisible: false,
  pendingClarification: null as ClarificationPayload | null,
  gpJobProgress: null as GPJobProgress | null,
  error: null,
}

export const useAgentStore = create<AgentState>()(
  devtools(
    (set) => ({
  ...initialState,

  setConnected: (connected) => set({ isConnected: connected }),

  setSessionId: (sessionId) => set({ sessionId }),

  setListening: (listening) => set({ isListening: listening }),

  setSpeaking: (speaking) => set({ isSpeaking: speaking }),

  setProcessing: (processing) => set({ isProcessing: processing }),

  setProcessingStep: (step) => set({ processingStep: step }),

  setNarration: (text) => set({ narration: text }),

  appendNarration: (text) => set((state) => ({
    narration: state.narration + text
  })),

  addMarker: (marker) => set((state) => ({
    markers: [...state.markers.filter(m => m.id !== marker.id), marker]
  })),

  removeMarker: (markerId) => set((state) => ({
    markers: state.markers.filter(m => m.id !== markerId)
  })),

  clearMarkers: () => set({ markers: [] }),

  setStats: (stats) => set({ stats }),

  addAction: (action) => set((state) => ({
    pendingActions: [...state.pendingActions, action]
  })),

  setVisualization: (viz) => set({ currentVisualization: viz }),

  setSpotlightData: (data) => set({
    spotlightData: data,
    isSpotlightVisible: data !== null
  }),

  hideSpotlight: () => set({ isSpotlightVisible: false }),

  setPendingClarification: (clarification) => set({ pendingClarification: clarification }),

  setGPJobProgress: (progress) => set({ gpJobProgress: progress }),

  setError: (error) => set({ error }),

  addUserMessage: (content) => set((state) => ({
    conversationHistory: [
      ...state.conversationHistory,
      { role: 'user' as const, content, timestamp: Date.now() }
    ].slice(-12) // Keep last 12 messages (matches backend limit)
  })),

  addAssistantMessage: (content) => set((state) => ({
    conversationHistory: [
      ...state.conversationHistory,
      { role: 'assistant' as const, content, timestamp: Date.now() }
    ].slice(-12) // Keep last 12 messages (matches backend limit)
  })),

  clearConversationHistory: () => set({ conversationHistory: [] }),

  reset: () => set(initialState),
    }),
    { name: 'AgentStore' }
  )
)

// Expose store for debugging in browser console
if (typeof window !== 'undefined') {
  (window as any).__AGENT_STORE__ = useAgentStore
}
