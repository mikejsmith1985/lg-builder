// Entry point — mounts the React app into the DOM root element
import React from 'react'
import ReactDOM from 'react-dom/client'
import App from './App'
import './index.css'

// Always enable dark mode — the UI is dark-first by design
document.documentElement.classList.add('dark')

ReactDOM.createRoot(document.getElementById('root')!).render(
  <React.StrictMode>
    <App />
  </React.StrictMode>,
)
