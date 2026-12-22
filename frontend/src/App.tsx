import { useState } from 'react'
import type { FormEvent } from 'react'
import { enterRoom, loadSession, storeSession } from './hooks/useRoom'
import type { Session } from './protocol/messages'
import { Room } from './components/Room'
import { Brand, Squid } from './components/InklingArt'
import { Analytics } from '@vercel/analytics/react';
import './App.css'

function Landing({ onEnter }: { onEnter: (session: Session) => void }) {
  const [mode, setMode] = useState<'home' | 'host' | 'join'>('home')
  const [name, setName] = useState('')
  const [code, setCode] = useState(new URLSearchParams(location.search).get('room') ?? '')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)

  async function submit(event: FormEvent) {
    event.preventDefault()
    setBusy(true)
    setError('')
    try {
      onEnter(await enterRoom(name.trim(), mode === 'join' ? code.trim().toUpperCase() : undefined))
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Unable to connect.')
    } finally { setBusy(false) }
  }

  return <main className="landing">
    <header className="topbar"><Brand /></header>
    <Analytics/>
    <div className="landing-grid">
      <section className="hero">
        <Squid className="hero-squid" />
        <h1>Draw with friends</h1>
        <p>A drawing and guessing game for 2–5 players, with a limited supply of ink.</p>
      </section>
      <section className="entry-card panel">
        {mode === 'home' ? <>
          <h2>Play Inkling</h2>
          <button className="primary wide" onClick={() => setMode('host')}>Host a game</button>
          <button className="secondary wide" onClick={() => setMode('join')}>Join a room</button>
        </> : <>
          <button className="text-button" onClick={() => { setMode('home'); setError('') }}>Back</button>
          <h2>{mode === 'host' ? 'Create a room' : 'Join a room'}</h2>
          <form onSubmit={submit}>
            <label className="field">Display name<input autoFocus required maxLength={24} value={name} onChange={e => setName(e.target.value)} placeholder="Your name" /></label>
            {mode === 'join' && <label className="field">Room code<input required minLength={4} maxLength={4} pattern="[A-Za-z]{4}" value={code} onChange={e => setCode(e.target.value.toUpperCase())} placeholder="ABCD" className="code-input" /></label>}
            {error && <p role="alert" className="error">{error}</p>}
            <button className="primary wide" disabled={busy || !name.trim()}>{busy ? 'Connecting…' : mode === 'host' ? 'Create room' : 'Join game'}</button>
          </form>
        </>}
        <div className="entry-footer">Private rooms expire after 30 minutes.</div>
      </section>
    </div>
  </main>
}

export default function App() {
  const [session, setSession] = useState(loadSession)
  function enter(next: Session) { storeSession(next); setSession(next) }
  function exit() { storeSession(null); setSession(null) }
  return session ? <Room key={session.token} session={session} onExit={exit} /> : <Landing onEnter={enter} />
}
