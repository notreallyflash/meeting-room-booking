import { QueryClientProvider } from '@tanstack/react-query'
import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import { RouterProvider, createBrowserRouter } from 'react-router'
import { App } from './App'
import './index.css'
import { reportRenderError } from './lib/reportRenderError'
import { createAppQueryClient } from './queryClient'

const queryClient = createAppQueryClient()
// A data router, so that a page can hold a navigation while unsaved work is saved
// (the meeting workspace's notes). The routes themselves are still declared in App.
const router = createBrowserRouter([{ path: '*', element: <App /> }])

// Render errors caught by AppErrorBoundary are logged in full in development only.
createRoot(document.getElementById('root')!, { onCaughtError: reportRenderError }).render(
  <StrictMode>
    <QueryClientProvider client={queryClient}>
      <RouterProvider router={router} />
    </QueryClientProvider>
  </StrictMode>,
)
