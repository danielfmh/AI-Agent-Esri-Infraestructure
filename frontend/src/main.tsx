import ReactDOM from 'react-dom/client'
import App from './App'
import './styles/globals.css'

// Suppress harmless ArcGIS/Lit warnings that cannot be fixed via config
const suppressPatterns = ['Multiple versions of Lit', 'Calcite Components', 'Using Calcite']
const shouldSuppress = (args: unknown[]) => {
  const msg = String(args[0])
  return suppressPatterns.some(pattern => msg.includes(pattern))
}
const originalWarn = console.warn
const originalLog = console.log
console.warn = (...args: unknown[]) => !shouldSuppress(args) && originalWarn.apply(console, args)
console.log = (...args: unknown[]) => !shouldSuppress(args) && originalLog.apply(console, args)

// Configure ArcGIS assets path - must match installed version (4.34)
import esriConfig from '@arcgis/core/config'
esriConfig.assetsPath = 'https://js.arcgis.com/4.34/@arcgis/core/assets'

ReactDOM.createRoot(document.getElementById('root')!).render(
  // StrictMode disabled temporarily - causes double mount issues with ArcGIS
  <App />,
)
