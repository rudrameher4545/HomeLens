import { useQuery, useQueryClient } from '@tanstack/react-query'
import { motion } from 'framer-motion'
import { Lock } from 'lucide-react'
import { lazy, Suspense, useEffect, useState } from 'react'
import { Route, Routes, useLocation } from 'react-router-dom'
import ScrollManager from './components/ScrollManager'
import Layout from './components/Layout'
import { Button, Input, Skeleton } from './components/ui'
import { api, ApiError, setCsrf, setUnauthorizedHandler } from './lib/api'

const PhotosPage = lazy(() => import('./pages/Photos'))
const PeoplePage = lazy(() => import('./pages/People'))
const PersonPage = lazy(() => import('./pages/Person'))
const AlbumsPage = lazy(() => import('./pages/Albums'))
const AlbumPage = lazy(() => import('./pages/Album'))
const MapPage = lazy(() => import('./pages/Map'))
const MemoriesPage = lazy(() => import('./pages/Memories'))
const FoldersPage = lazy(() => import('./pages/Folders'))
const DuplicatesPage = lazy(() => import('./pages/Duplicates'))
const UnknownPage = lazy(() => import('./pages/Unknown'))
const ReviewPage = lazy(() => import('./pages/Review'))
const SearchPage = lazy(() => import('./pages/Search'))
const SettingsPage = lazy(() => import('./pages/Settings'))
const OverviewPage = lazy(() => import('./pages/Overview'))
const ReelsPage = lazy(() => import('./pages/Reels'))

interface AuthStatus {
  setup_required: boolean
  authenticated: boolean
  csrf: string | null
  loopback: boolean
  https: boolean
}

export default function App() {
  const qc = useQueryClient()
  const status = useQuery({ queryKey: ['auth'], queryFn: () => api.get<AuthStatus>('/api/auth/status'), staleTime: Infinity })
  useEffect(() => {
    setUnauthorizedHandler(() => qc.invalidateQueries({ queryKey: ['auth'] }))
  }, [qc])
  if (status.data?.csrf) setCsrf(status.data.csrf)

  if (status.isLoading) return <div className="h-dvh grid place-items-center"><Skeleton className="h-10 w-10 rounded-full" /></div>
  if (status.isError) return <div className="h-dvh grid place-items-center text-muted">Cannot reach the server.</div>
  const s = status.data!
  if (!s.authenticated) return <AuthScreen setup={s.setup_required} loopback={s.loopback} />
  return <Shell />
}

function Shell() {
  const location = useLocation()
  return (
    <Layout>
      <ScrollManager />
      <Suspense fallback={<div className="p-8"><Skeleton className="h-8 w-48" /></div>}>
        <Routes location={location}>
          <Route path="/" element={<PhotosPage />} />
          <Route path="/overview" element={<OverviewPage />} />
          <Route path="/reels" element={<ReelsPage />} />
          <Route path="/favorites" element={<PhotosPage mode="favorites" />} />
          <Route path="/recent" element={<PhotosPage mode="recent" />} />
          <Route path="/trash" element={<PhotosPage mode="trash" />} />
          <Route path="/people" element={<PeoplePage />} />
          <Route path="/people/:id" element={<PersonPage />} />
          <Route path="/review" element={<ReviewPage />} />
          <Route path="/unknown" element={<UnknownPage />} />
          <Route path="/albums" element={<AlbumsPage />} />
          <Route path="/albums/:id" element={<AlbumPage />} />
          <Route path="/map" element={<MapPage />} />
          <Route path="/memories" element={<MemoriesPage />} />
          <Route path="/folders" element={<FoldersPage />} />
          <Route path="/duplicates" element={<DuplicatesPage />} />
          <Route path="/search" element={<SearchPage />} />
          <Route path="/settings" element={<SettingsPage />} />
          <Route path="*" element={<PhotosPage />} />
        </Routes>
      </Suspense>
    </Layout>
  )
}

function AuthScreen({ setup, loopback }: { setup: boolean; loopback: boolean }) {
  const qc = useQueryClient()
  const [pw, setPw] = useState('')
  const [pw2, setPw2] = useState('')
  const [err, setErr] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  async function submit(e: React.FormEvent) {
    e.preventDefault()
    setErr(null)
    if (setup && pw !== pw2) return setErr('Passwords do not match.')
    setBusy(true)
    try {
      const r = await api.post<{ csrf: string }>(setup ? '/api/auth/setup' : '/api/auth/login', { password: pw })
      setCsrf(r.csrf)
      await qc.invalidateQueries()
    } catch (e) {
      setErr(e instanceof ApiError ? e.message : 'Something went wrong.')
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="min-h-dvh grid place-items-center px-6 pt-safe pb-safe">
      <motion.form
        onSubmit={submit}
        initial={{ opacity: 0, y: 12 }}
        animate={{ opacity: 1, y: 0 }}
        className="w-full max-w-sm flex flex-col items-center text-center"
      >
        <div className="h-16 w-16 rounded-[22px] bg-fg text-bg grid place-items-center mb-6 shadow-xl">
          <Lock size={26} />
        </div>
        <h1 className="font-display text-[28px] font-bold tracking-tight">HomeLens</h1>
        <p className="text-muted mt-1 mb-8 text-[15px]">
          {setup ? 'Create the owner password for your private library.' : 'Enter your password to continue.'}
        </p>
        {setup && !loopback ? (
          <p className="text-[15px] text-warn">First-time setup must be completed on the host device, at {`${location.protocol}//localhost:${location.port || (location.protocol === "https:" ? "443" : "80")}`}.</p>
        ) : (
          <>
            <Input type="password" autoFocus autoComplete={setup ? 'new-password' : 'current-password'} placeholder="Password" value={pw} onChange={(e) => setPw(e.target.value)} />
            {setup && (
              <Input className="mt-3" type="password" autoComplete="new-password" placeholder="Confirm password" value={pw2} onChange={(e) => setPw2(e.target.value)} />
            )}
            {setup && <p className="text-[13px] text-muted mt-2 self-start">At least 10 characters.</p>}
            {err && <p className="text-danger text-sm mt-3">{err}</p>}
            <Button variant="primary" size="lg" className="w-full mt-6" disabled={busy || !pw}>
              {setup ? 'Create password' : 'Unlock'}
            </Button>
          </>
        )}
      </motion.form>
    </div>
  )
}
