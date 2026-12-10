import {
  Activity,
  CircleDollarSign,
  Cpu,
  ExternalLink,
  LayoutDashboard,
  ListChecks,
} from 'lucide-react'
import { NavLink, Outlet, useLocation } from 'react-router-dom'

const navigation = [
  { to: '/', label: 'Dashboard', icon: LayoutDashboard, end: true },
  { to: '/jobs', label: 'Jobs', icon: ListChecks },
  { to: '/nodes', label: 'GPU Nodes', icon: Cpu },
  { to: '/cost', label: 'Cost reports', icon: CircleDollarSign },
]

const pageNames: Record<string, string> = {
  '/': 'Overview',
  '/jobs': 'Jobs',
  '/nodes': 'GPU Nodes',
  '/cost': 'Cost reports',
}

const docsUrl =
  import.meta.env.VITE_API_DOCS_URL || 'http://127.0.0.1:8000/docs'

export function AppLayout() {
  const location = useLocation()
  const pageName = pageNames[location.pathname] ?? 'Overview'

  return (
    <div className="app-shell">
      <aside className="sidebar">
        <NavLink className="brand" to="/" aria-label="Northwind Broker home">
          <span className="brand-mark">
            <Cpu size={18} strokeWidth={2.2} />
          </span>
          <span>
            Northwind Labs
            <small>GPU job broker</small>
          </span>
        </NavLink>

        <div className="nav-label">Workspace</div>
        <nav className="sidebar-nav" aria-label="Main navigation">
          {navigation.map(({ to, label, icon: Icon, end }) => (
            <NavLink
              key={to}
              className={({ isActive }) => `nav-link${isActive ? ' active' : ''}`}
              end={end}
              to={to}
            >
              <Icon size={16} strokeWidth={1.9} />
              {label}
            </NavLink>
          ))}
        </nav>

        <div className="sidebar-footer">
          <strong>Simulation mode</strong>
          <br />
          No real cloud resources are used.
        </div>
      </aside>

      <div className="main-area">
        <header className="topbar">
          <div className="breadcrumb">
            Broker <span aria-hidden="true">/</span>{' '}
            <strong style={{ color: '#596478' }}>{pageName}</strong>
          </div>
          <div className="topbar-right">
            <span className="api-indicator">
              <Activity size={14} color="#737ce0" />
              Simulated environment
            </span>
            <a className="docs-link" href={docsUrl} target="_blank" rel="noreferrer">
              API docs <ExternalLink size={12} />
            </a>
          </div>
        </header>
        <main className="content">
          <Outlet />
        </main>
      </div>
    </div>
  )
}
