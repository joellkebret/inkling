import { useCallback, useEffect, useRef, useState } from 'react'
import { DrawingHistory } from '../drawing/canvas'
import type { ClientAction, ReplayRound, RoomState, ServerEvent, Session } from '../protocol/messages'

const API = (import.meta.env.VITE_API_URL || 'http://localhost:8000').replace(/\/$/, '')
const KEY = 'inkling-session'

export function loadSession(): Session | null {
  try {
    const raw = localStorage.getItem(KEY)
    if (!raw) return null
    const saved = JSON.parse(raw) as Session
    return saved.token && saved.room_code && saved.player_id ? saved : null
  } catch { return null }
}

export function storeSession(session: Session | null) {
  try {
    if (session) localStorage.setItem(KEY, JSON.stringify(session))
    else localStorage.removeItem(KEY)
  } catch { /* The current tab still works if storage is unavailable. */ }
}

export async function enterRoom(name: string, code?: string): Promise<Session> {
  // Reserve a room seat over HTTP before connecting the WebSocket
  const response = await fetch(code ? API + '/rooms/' + encodeURIComponent(code) + '/join' : API + '/rooms', {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ name }),
  })
  const data = await response.json()
  if (!response.ok) throw new Error(data.message || 'Unable to enter room.')
  return data as Session
}

export function useRoom(session: Session | null) {
  const [state, setState] = useState<RoomState | null>(null)
  const [status, setStatus] = useState<'connecting' | 'connected' | 'reconnecting' | 'expired' | 'invalid'>('connecting')
  const [error, setError] = useState('')
  const [hint, setHint] = useState('')
  const [replays, setReplays] = useState<ReplayRound[] | null>(null)
  const [ink, setInk] = useState<number | null>(null)
  const socket = useRef<WebSocket | null>(null)
  // Drawing history stays outside React state to avoid re-rendering the canvas
  const history = useRef(new DrawingHistory())
  const clockOffset = useRef(0)
  const stateRef = useRef<RoomState | null>(null)
  const send = useCallback((action: ClientAction) => {
    if (socket.current?.readyState !== WebSocket.OPEN) return false
    // Don't keep adding messages if the socket is backed up
    if (socket.current.bufferedAmount > 256_000) return false
    socket.current.send(JSON.stringify(action))
    return true
  }, [])

  useEffect(() => {
    if (!session) return
    let stopped = false
    let attempts = 0
    let retry: ReturnType<typeof setTimeout>
    let terminal = false
    let inkFrame: ReturnType<typeof setTimeout> | undefined
    let pendingInk = 0
    let synchronizing = false
    const updateInk = (value: number) => {
      // Update the ink bar at most once every 80ms
      pendingInk = value
      if (!inkFrame) inkFrame = setTimeout(() => {
        inkFrame = undefined
        setInk(pendingInk)
      }, 80)
    }
    const connect = () => {
      if (stopped || terminal) return
      setStatus(attempts ? 'reconnecting' : 'connecting')
      const url = new URL(API + '/ws/' + session.room_code)
      url.protocol = url.protocol === 'https:' ? 'wss:' : 'ws:'
      const ws = new WebSocket(url)
      socket.current = ws
      ws.onopen = () => ws.send(JSON.stringify({ type: 'authenticate', token: session.token }))
      ws.onmessage = (message) => {
        // Ignore messages from a socket that has already been replaced
        if (stopped || socket.current !== ws) return
        let event: ServerEvent
        try { event = JSON.parse(message.data) as ServerEvent } catch { return }
        switch (event.type) {
          case 'authenticated':
            attempts = 0
            setError('')
            break
          case 'room_state':
          case 'state_sync': {
            const previous = stateRef.current
            const { events, ...snapshot } = event
            if (previous?.game_id !== event.game_id) setReplays(null)
            if (previous?.round_id !== event.round_id) setHint('')
            clockOffset.current = event.server_time - Date.now()
            // Rebuild the canvas on reconnect or when a new round starts
            if (event.type === 'state_sync' || history.current.roundId !== event.round_id) {
              history.current.reset(event.round_id, events ?? [])
              synchronizing = false
            }
            stateRef.current = snapshot
            setState(snapshot)
            if (previous?.round_id !== event.round_id || event.type === 'state_sync') {
              if (inkFrame) clearTimeout(inkFrame)
              inkFrame = undefined
              setInk(event.ink)
            } else {
              updateInk(event.ink)
            }
            setStatus('connected')
            break
          }
          case 'drawing_event':
            if (event.round_id !== history.current.roundId || synchronizing) break
            // Request the full history if a sequence number is missing
            if (!history.current.accept(event.event)) {
              synchronizing = true
              send({ type: 'request_sync' })
            }
            updateInk(event.ink)
            break
          case 'drawing_rejected':
            // Remove strokes the server didn't accept
            history.current.reject(event.action_id)
            updateInk(event.ink)
            setError(event.message)
            break
          case 'guess_close': setHint(event.text); break
          case 'replay_data': setReplays(event.rounds); break
          case 'room_expired':
            terminal = true
            setStatus('expired')
            storeSession(null)
            break
          case 'error': setError(event.message); break
        }
      }
      ws.onclose = (event) => {
        if (stopped || socket.current !== ws) return
        if (terminal || event.code === 4004) {
          terminal = true
          setStatus('expired')
          storeSession(null)
          return
        }
        if (event.code === 4001 || event.code === 1008) {
          terminal = true
          setStatus('invalid')
          storeSession(null)
          return
        }
        setStatus('reconnecting')
        // Increase the delay after each failed connection, up to 10 seconds
        retry = setTimeout(connect, Math.min(10_000, 500 * 2 ** Math.min(attempts++, 5)))
      }
    }
    // Delay connecting so StrictMode's initial cleanup doesn't consume a lobby seat
    retry = setTimeout(connect, 0)
    return () => {
      stopped = true
      clearTimeout(retry)
      if (inkFrame) clearTimeout(inkFrame)
      socket.current?.close()
      socket.current = null
    }
  }, [session, send])

  return { state, status, error, setError, hint, setHint, replays, ink, history, clockOffset, send }
}
