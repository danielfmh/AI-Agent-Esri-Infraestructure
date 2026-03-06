import { useState, useCallback, useEffect, useRef, Component } from 'react'
import type { ReactNode, ErrorInfo } from 'react'
import { logger } from './utils/logger'
import { GeoScene } from './components/Map/SceneView'
import { NarrationPanel } from './components/UI/NarrationPanel'
import { VoiceIndicator } from './components/UI/VoiceIndicator'
import { StatsDisplay } from './components/UI/StatsDisplay'
import { UserMenu } from './components/UI/UserMenu'
import { AgentInterface } from './components/Agent/AgentInterface'
import { MapSelector } from './components/Auth/MapSelector'
import { SpotlightBanner } from './components/UI/SpotlightBanner'
import { useAgentStore } from './stores/agentStore'
import { useArcGISAuth } from './hooks/useArcGISAuth'
import type SceneViewType from '@arcgis/core/views/SceneView'
import Point from '@arcgis/core/geometry/Point'


class ErrorBoundary extends Component<
  { children: ReactNode },
  { hasError: boolean; error: Error | null }
> {
  constructor(props: { children: ReactNode }) {
    super(props)
    this.state = { hasError: false, error: null }
  }

  static getDerivedStateFromError(error: Error) {
    return { hasError: true, error }
  }

  componentDidCatch(error: Error, info: ErrorInfo) {
    console.error('[ErrorBoundary] Uncaught error:', error, info.componentStack)
  }

  render() {
    if (this.state.hasError) {
      return (
        <div className="flex items-center justify-center h-screen bg-geo-darker text-white">
          <div className="text-center max-w-md p-8">
            <h1 className="text-2xl font-bold mb-4">Algo sali&oacute; mal</h1>
            <p className="text-white/60 mb-6">
              {this.state.error?.message || 'Error inesperado en la aplicaci\u00f3n.'}
            </p>
            <button
              onClick={() => window.location.reload()}
              className="px-6 py-2 bg-cyan-500 hover:bg-cyan-400 rounded-lg transition-colors"
            >
              Recargar
            </button>
          </div>
        </div>
      )
    }
    return this.props.children
  }
}


function App() {
  const [sceneView, setSceneView] = useState<SceneViewType | null>(null)
  const [showMapSelector, setShowMapSelector] = useState(false)
  const [mapSelectorKey, setMapSelectorKey] = useState(0)
  const sceneViewRef = useRef<SceneViewType | null>(null)
  const { narration, stats, isListening, isSpeaking, isProcessing, processingStep, spotlightData, isSpotlightVisible } = useAgentStore()
  const [spotlightScreenPos, setSpotlightScreenPos] = useState<{ x: number; y: number } | null>(null)

  // Auth state
  const {
    isAuthenticated,
    username,
    login,
    logout,
    availableMaps,
    selectedMap,
    isLoadingMaps,
    selectMap,
    // clearSelectedMap available via hook if needed
    fetchMaps,
    isReady,
  } = useArcGISAuth()

  // Handle map selection
  const handleSelectMap = useCallback(async (mapId: string, mapTitle: string) => {
    await selectMap(mapId, mapTitle)
    setShowMapSelector(false)
  }, [selectMap])

  // Handle change map button
  const handleChangeMap = useCallback(() => {
    setMapSelectorKey(prev => prev + 1)
    fetchMaps()
    setShowMapSelector(true)
  }, [fetchMaps])

  // Show map selector if authenticated but no map selected
  const shouldShowMapSelector = isAuthenticated && (!selectedMap || showMapSelector)

  // Trigger resize when modal closes to ensure map adjusts properly
  useEffect(() => {
    if (!shouldShowMapSelector && sceneViewRef.current) {
      // Small delay to let the DOM update, then trigger resize
      const timer = setTimeout(() => {
        window.dispatchEvent(new Event('resize'))
      }, 100)
      return () => clearTimeout(timer)
    }
  }, [shouldShowMapSelector])

  const handleViewReady = useCallback((view: SceneViewType) => {
    setSceneView(view)
    sceneViewRef.current = view
    logger.log('SceneView ready:', view)
  }, [])

  // Calculate screen position for spotlight banner
  useEffect(() => {
    if (!sceneView || !spotlightData?.coordinates || !isSpotlightVisible) {
      setSpotlightScreenPos(null)
      return
    }

    const updateScreenPosition = () => {
      try {
        const point = new Point({
          longitude: spotlightData.coordinates.longitude,
          latitude: spotlightData.coordinates.latitude,
        })
        const screenPoint = sceneView.toScreen(point)
        if (screenPoint) {
          setSpotlightScreenPos({ x: screenPoint.x, y: screenPoint.y })
        }
      } catch {
        // Point might be off-screen
        setSpotlightScreenPos(null)
      }
    }

    // Update position initially
    updateScreenPosition()

    // Update position when camera moves
    const handle = sceneView.watch('camera', updateScreenPosition)

    return () => {
      handle.remove()
    }
  }, [sceneView, spotlightData, isSpotlightVisible])

  return (
    <div className="relative w-screen h-screen bg-geo-darker overflow-hidden">
      {/* Main 3D Map */}
      <GeoScene onViewReady={handleViewReady} />

      {/* UI Overlays */}
      <div className="absolute inset-0 pointer-events-none">
        {/* Top Right - User Menu */}
        <div className="absolute top-4 right-4 pointer-events-auto z-50">
          <UserMenu
            username={username}
            isAuthenticated={isAuthenticated}
            selectedMapTitle={selectedMap?.title}
            onLogin={login}
            onLogout={logout}
            onChangeMap={handleChangeMap}
          />
        </div>

        {/* Top Left - Stats Display (when present) */}
        {stats && (
          <div className="absolute top-6 left-6 pointer-events-auto">
            <StatsDisplay
              value={stats.value}
              label={stats.label}
              unit={stats.unit}
              color={stats.color}
            />
          </div>
        )}

        {/* Bottom Left - Narration Panel (transparent, minimal) */}
        <div className="absolute bottom-8 left-8 max-w-md pointer-events-auto">
          <NarrationPanel text={narration} />
        </div>

        {/* Spotlight Banner - Center-bottom, appears for single-result queries */}
        {isSpotlightVisible && spotlightData && (
          <SpotlightBanner screenPosition={spotlightScreenPos} />
        )}

        {/* Bottom Right - Agent Interface with integrated status */}
        <div className="absolute bottom-6 right-6 pointer-events-auto">
          <div className="flex flex-col items-end gap-2">
            {/* Minimal processing indicator */}
            <VoiceIndicator
              isListening={isListening}
              isSpeaking={isSpeaking}
              isProcessing={isProcessing}
              processingStep={processingStep}
            />
            {/* Only show chat if ready (authenticated + map selected) */}
            {isReady ? (
              <AgentInterface sceneView={sceneView} />
            ) : isAuthenticated ? (
              <div className="text-white/60 text-sm bg-black/30 px-4 py-2 rounded-lg backdrop-blur-sm">
                Selecciona un mapa para comenzar
              </div>
            ) : null}
          </div>
        </div>
      </div>

      {/* Map Selector Modal */}
      {shouldShowMapSelector && (
        <>
          <div
            className="fixed inset-0 bg-black/40 backdrop-blur-md z-40"
            onClick={() => {
              if (selectedMap) {
                setShowMapSelector(false)
                // Trigger resize after modal closes
                setTimeout(() => window.dispatchEvent(new Event('resize')), 100)
              }
            }}
          />
          <div className="fixed inset-0 flex items-center justify-center z-50 pointer-events-none">
            <div className="pointer-events-auto">
              <MapSelector
                key={mapSelectorKey}
                maps={availableMaps}
                isLoading={isLoadingMaps}
                onSelect={handleSelectMap}
                onCancel={selectedMap ? () => setShowMapSelector(false) : undefined}
                selectedMapId={selectedMap?.id}
              />
            </div>
          </div>
        </>
      )}
    </div>
  )
}

function AppWithBoundary() {
  return (
    <ErrorBoundary>
      <App />
    </ErrorBoundary>
  )
}

export default AppWithBoundary
