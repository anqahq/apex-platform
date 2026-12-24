import React from 'react'
import { createRoot } from 'react-dom/client'
import { Widget } from './Widget'
import styles from './styles.css?inline'

// Capture before any async work — only valid during synchronous script evaluation.
const script = document.currentScript as HTMLScriptElement | null

function mount() {
  if (!script) {
    console.error('[Apex Widget] document.currentScript is null — widget cannot self-configure.')
    return
  }

  const agentId = script.dataset.agentId ?? ''
  const token = script.dataset.token ?? ''
  const apiBase = script.dataset.apiBase ?? ''

  if (!agentId || !token) {
    console.error('[Apex Widget] data-agent-id and data-token are required.')
    return
  }
  if (!apiBase) {
    console.error('[Apex Widget] data-api-base is required (e.g. https://api.yoursite.com).')
    return
  }

  const welcomeMessage = script.dataset.welcomeMessage ?? 'Hi! How can I help you today?'
  const theme = (script.dataset.theme === 'dark' ? 'dark' : 'light') as 'light' | 'dark'
  const position = (
    script.dataset.position === 'bottom-left' ? 'bottom-left' : 'bottom-right'
  ) as 'bottom-right' | 'bottom-left'

  const host = document.createElement('div')
  host.setAttribute('data-apex-widget', '')
  document.body.appendChild(host)

  const shadow = host.attachShadow({ mode: 'open' })

  const styleEl = document.createElement('style')
  styleEl.textContent = styles
  shadow.appendChild(styleEl)

  const mountEl = document.createElement('div')
  shadow.appendChild(mountEl)

  createRoot(mountEl).render(
    <Widget
      agentId={agentId}
      token={token}
      apiBase={apiBase}
      welcomeMessage={welcomeMessage}
      theme={theme}
      position={position}
    />,
  )
}

if (document.readyState === 'loading') {
  document.addEventListener('DOMContentLoaded', mount)
} else {
  mount()
}
