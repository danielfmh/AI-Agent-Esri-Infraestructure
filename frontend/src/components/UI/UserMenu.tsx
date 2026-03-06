/**
 * UserMenu Component
 *
 * Minimal user menu showing username with dropdown for settings/logout
 */

import { useState, useRef, useEffect } from 'react'
import './UserMenu.css'

interface UserMenuProps {
  username: string | null
  isAuthenticated: boolean
  selectedMapTitle?: string | null
  onLogin: () => void
  onLogout: () => void
  onChangeMap: () => void
}

export function UserMenu({
  username,
  isAuthenticated,
  selectedMapTitle,
  onLogin,
  onLogout,
  onChangeMap,
}: UserMenuProps) {
  const [isOpen, setIsOpen] = useState(false)
  const menuRef = useRef<HTMLDivElement>(null)

  // Close menu when clicking outside or pressing Escape
  useEffect(() => {
    const handleClickOutside = (event: MouseEvent) => {
      if (menuRef.current && !menuRef.current.contains(event.target as Node)) {
        setIsOpen(false)
      }
    }
    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape' && isOpen) {
        setIsOpen(false)
      }
    }

    document.addEventListener('mousedown', handleClickOutside)
    document.addEventListener('keydown', handleKeyDown)
    return () => {
      document.removeEventListener('mousedown', handleClickOutside)
      document.removeEventListener('keydown', handleKeyDown)
    }
  }, [isOpen])

  if (!isAuthenticated) {
    return (
      <button className="user-menu-login" onClick={onLogin}>
        <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
          <path d="M15 3h4a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2h-4" />
          <polyline points="10 17 15 12 10 7" />
          <line x1="15" y1="12" x2="3" y2="12" />
        </svg>
        Iniciar sesión
      </button>
    )
  }

  return (
    <div className="user-menu" ref={menuRef}>
      <button
        className="user-menu-button"
        onClick={() => setIsOpen(!isOpen)}
        aria-haspopup="true"
        aria-expanded={isOpen}
      >
        <div className="user-avatar">
          {username?.[0]?.toUpperCase() || 'U'}
        </div>
        <span className="user-name">{username}</span>
        <svg
          className={`user-menu-chevron ${isOpen ? 'open' : ''}`}
          width="12"
          height="12"
          viewBox="0 0 24 24"
          fill="none"
          stroke="currentColor"
          strokeWidth="2"
        >
          <polyline points="6 9 12 15 18 9" />
        </svg>
      </button>

      {isOpen && (
        <div className="user-menu-dropdown" role="menu">
          {selectedMapTitle && (
            <div className="user-menu-info">
              <span className="user-menu-label">Mapa activo:</span>
              <span className="user-menu-value">{selectedMapTitle}</span>
            </div>
          )}

          <button className="user-menu-item" role="menuitem" onClick={() => { onChangeMap(); setIsOpen(false); }}>
            <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
              <polygon points="1 6 1 22 8 18 16 22 23 18 23 2 16 6 8 2 1 6" />
              <line x1="8" y1="2" x2="8" y2="18" />
              <line x1="16" y1="6" x2="16" y2="22" />
            </svg>
            Cambiar mapa
          </button>

          <div className="user-menu-divider" />

          <button className="user-menu-item danger" role="menuitem" onClick={() => { onLogout(); setIsOpen(false); }}>
            <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
              <path d="M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4" />
              <polyline points="16 17 21 12 16 7" />
              <line x1="21" y1="12" x2="9" y2="12" />
            </svg>
            Cerrar sesión
          </button>
        </div>
      )}
    </div>
  )
}

export default UserMenu
