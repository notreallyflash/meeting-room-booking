import { QueryClientProvider } from '@tanstack/react-query'
import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import { BrowserRouter } from 'react-router'
import { App } from './App'
import './index.css'
import { reportRenderError } from './lib/reportRenderError'
import { createAppQueryClient } from './queryClient'

const queryClient = createAppQueryClient()

// Render errors caught by AppErrorBoundary are logged in full in development only.
createRoot(document.getElementById('root')!, { onCaughtError: reportRenderError }).render(
  <StrictMode>
    <QueryClientProvider client={queryClient}>
      <BrowserRouter>
        <App />
      </BrowserRouter>
    </QueryClientProvider>
  </StrictMode>,
)
