import { NavLink, Outlet } from 'react-router-dom'
import { useQuery } from '@tanstack/react-query'
import { AudioLines, CircleAlert, History, Loader2, Mic, Settings } from 'lucide-react'
import { api } from '../api'

const NAV = [
  { to: '/', label: 'Studio', icon: AudioLines, end: true },
  { to: '/voices', label: 'Voices', icon: Mic },
  { to: '/history', label: 'History', icon: History },
  { to: '/settings', label: 'Settings', icon: Settings },
]

export function useHealth() {
  return useQuery({
    queryKey: ['health'],
    queryFn: api.health,
    refetchInterval: (q) => (q.state.data?.model_state === 'ready' ? 15000 : 2500),
    retry: false,
  })
}

export default function Layout() {
  const health = useHealth()
  const h = health.data
  return (
    <div className="shell">
      <nav className="sidebar" aria-label="Main">
        <div className="brand">
          <img src="/favicon.svg" alt="" />
          <b>Voice Clone</b>
        </div>
        {NAV.map((n) => (
          <NavLink key={n.to} to={n.to} end={n.end} className={({ isActive }) => `nav-link ${isActive ? 'active' : ''}`}>
            <n.icon size={19} />
            <span>{n.label}</span>
          </NavLink>
        ))}
        <div className="sidebar-foot">{h ? `v${h.version}` : ''}</div>
      </nav>
      <div className="main">
        {health.isError && (
          <div className="banner error"><CircleAlert size={17} />Cannot reach the Voice Clone server. Start it with run_app.bat.</div>
        )}
        {h?.model_state === 'loading' && (
          <div className="banner"><Loader2 size={17} className="spin" />Model loading… first run can take a few minutes.</div>
        )}
        {h?.model_state === 'error' && (
          <div className="banner error"><CircleAlert size={17} />The model could not load. Open Settings for details.</div>
        )}
        <Outlet />
      </div>
    </div>
  )
}
