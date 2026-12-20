import { Bell, CircleAlert, LayoutDashboard, LogOut, Radio } from 'lucide-react'
import { useEffect, useState } from 'react'
import { Navigate, NavLink, Outlet, Route, Routes, useLocation } from 'react-router-dom'
import { session } from './api'
import { IncidentDetailsPage, IncidentsPage, NotificationsPage } from './IncidentPages'
import { DashboardPage, EditMonitorPage, MonitorDetails, MonitorForm, MonitorsPage } from './MonitorPages'
import { AuthPage, Brand } from './ui'

const navigation = [
  { name: 'Dashboard', path: '/', icon: LayoutDashboard },
  { name: 'Monitors', path: '/monitors', icon: Radio },
  { name: 'Incidents', path: '/incidents', icon: CircleAlert },
  { name: 'Notifications', path: '/notifications', icon: Bell },
]

function Layout() {
  return <div className="layout">
    <a className="skip-link" href="#main">Skip to content</a>
    <aside className="sidebar"><Brand />
      <nav aria-label="Main">
        {navigation.map(({ name, path, icon: Icon }) =>
          <NavLink key={path} to={path} end={path === '/'}><Icon size={19} />{name}</NavLink>)}
      </nav>
      <button onClick={() => session.set(null)} className="sign-out"><LogOut size={18} /> Sign out</button>
    </aside>
    <main className="workspace" id="main"><Outlet /></main>
  </div>
}

function MonitorRoute() {
  const { key, state } = useLocation()
  return <MonitorDetails key={key} message={state?.message} />
}

export function App() {
  const [token, setToken] = useState(session.get)
  useEffect(() => {
    const sync = () => setToken(session.get())
    window.addEventListener('apiwatch-session', sync)
    return () => window.removeEventListener('apiwatch-session', sync)
  }, [])

  return <Routes>
    <Route path="/login" element={token ? <Navigate to="/" replace /> : <AuthPage key="login" register={false} />} />
    <Route path="/register" element={token ? <Navigate to="/" replace /> : <AuthPage key="register" register />} />
    <Route element={token ? <Layout /> : <Navigate to="/login" replace />}>
      <Route index element={<DashboardPage />} />
      <Route path="monitors" element={<MonitorsPage />} />
      <Route path="monitors/new" element={<MonitorForm />} />
      <Route path="monitors/:id" element={<MonitorRoute />} />
      <Route path="monitors/:id/edit" element={<EditMonitorPage />} />
      <Route path="incidents" element={<IncidentsPage />} />
      <Route path="incidents/:id" element={<IncidentDetailsPage />} />
      <Route path="notifications" element={<NotificationsPage />} />
      <Route path="*" element={<Navigate to="/" replace />} />
    </Route>
  </Routes>
}
