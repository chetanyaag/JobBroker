import { lazy, Suspense } from 'react'
import { BrowserRouter, Navigate, Route, Routes } from 'react-router-dom'
import { AppLayout } from './components/AppLayout'
import { LoadingState } from './components/Feedback'

const DashboardPage = lazy(() =>
  import('./pages/DashboardPage').then((module) => ({
    default: module.DashboardPage,
  })),
)
const JobsPage = lazy(() =>
  import('./pages/JobsPage').then((module) => ({ default: module.JobsPage })),
)
const NodesPage = lazy(() =>
  import('./pages/NodesPage').then((module) => ({ default: module.NodesPage })),
)
const CostPage = lazy(() =>
  import('./pages/CostPage').then((module) => ({ default: module.CostPage })),
)

function App() {
  return (
    <BrowserRouter>
      <Suspense fallback={<div className="content"><LoadingState label="Loading page…" /></div>}>
        <Routes>
          <Route element={<AppLayout />}>
            <Route index element={<DashboardPage />} />
            <Route path="jobs" element={<JobsPage />} />
            <Route path="nodes" element={<NodesPage />} />
            <Route path="cost" element={<CostPage />} />
            <Route path="*" element={<Navigate to="/" replace />} />
          </Route>
        </Routes>
      </Suspense>
    </BrowserRouter>
  )
}

export default App
