/** @type {import('tailwindcss').Config} */
export default {
  content: [
    "./index.html",
    "./src/**/*.{js,ts,jsx,tsx}",
  ],
  theme: {
    extend: {
      colors: {
        'geo-dark': 'var(--color-bg-secondary)',
        'geo-darker': 'var(--color-bg-primary)',
        'geo-cyan': 'var(--color-cyan)',
        'geo-cyan-dark': 'var(--color-cyan-dark)',
        'geo-green': 'var(--color-green)',
        'geo-orange': 'var(--color-orange)',
        'geo-red': 'var(--color-red)',
        'geo-yellow': 'var(--color-yellow)',
      },
      fontFamily: {
        sans: ['Inter', 'system-ui', 'sans-serif'],
        mono: ['JetBrains Mono', 'monospace'],
      },
      animation: {
        'pulse-slow': 'pulse 3s cubic-bezier(0.4, 0, 0.6, 1) infinite',
      },
      backdropBlur: {
        xs: '2px',
      },
    },
  },
  plugins: [],
}
