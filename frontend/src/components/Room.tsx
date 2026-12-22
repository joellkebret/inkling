import { useEffect, useRef, useState } from 'react'
import type { FormEvent, RefObject } from 'react'
import { DrawingCanvas } from './DrawingCanvas'
import { Replay } from './Replay'
import { Brand, InkBottle, PlayerAvatar, Squid } from './InklingArt'
import { useRoom } from '../hooks/useRoom'
import type { Player, Session, RoomState } from '../protocol/messages'

function Countdown({ deadline, offset }: { deadline: number | null; offset: RefObject<number> }) {
  const [now, setNow] = useState(() => Date.now())
  // Update the timer locally using the server's deadline
  useEffect(() => {
    const timer = setInterval(() => setNow(Date.now()), 200)
    return () => clearInterval(timer)
  }, [])
  const seconds = deadline === null ? 0 : Math.max(0, Math.ceil((deadline - now - offset.current) / 1000))
  return <span className={'timer' + (seconds <= 10 ? ' urgent' : '')}>{Math.floor(seconds / 60)}:{String(seconds % 60).padStart(2, '0')}</span>
}

function PlayerList({ state, self }: { state: RoomState; self: string }) {
  // Keep join order in the lobby and sort by score during the game
  const players = [...state.players].sort((a, b) => state.phase === 'WAITING' ? 0 : b.score - a.score)
  return <aside className="panel players"><div className="panel-title"><h3>Players</h3><span>{players.length}/5</span></div>
    {players.map((player: Player) => <div key={player.id} className={'player-row' + (player.id === state.artist_id ? ' current-artist' : '') + (state.guessed_ids.includes(player.id) ? ' correct-player' : '')}>
      <PlayerAvatar seat={state.players.findIndex(p => p.id === player.id)} disconnected={!player.connected} />
      <div className="player-detail"><strong>{player.name}{player.id === self ? ' (you)' : ''}</strong><small>
        {!player.connected ? 'Disconnected' : player.id === state.artist_id ? 'Drawing' : state.guessed_ids.includes(player.id) ? '✓ Guessed' : state.phase === 'DRAWING' ? 'Guessing' : player.id === state.host_id ? 'Host' : 'Ready'}
      </small></div><strong className="score">{player.score}</strong>
    </div>)}
  </aside>
}

export function Room({ session, onExit }: { session: Session; onExit: () => void }) {
  const room = useRoom(session)
  const { state, status, error, setError, hint, setHint, history, send, ink, clockOffset, replays } = room
  const [message, setMessage] = useState('')
  const [replayGame, setReplayGame] = useState<string | null>(null)
  // Close the replay automatically when a new game starts
  const replayOpen = replayGame !== null && replayGame === state?.game_id
  const [copied, setCopied] = useState(false)
  const chatList = useRef<HTMLDivElement>(null)
  const chatCount = state?.chat.length ?? 0
  const lastChatId = state?.chat.at(-1)?.id
  // Scroll to the latest chat message without moving the canvas
  useEffect(() => {
    if (chatList.current) chatList.current.scrollTop = chatList.current.scrollHeight
  }, [chatCount, lastChatId])

  function leave() {
    send({ type: 'leave_room' })
    onExit()
  }

  async function copyCode() {
    try {
      await navigator.clipboard.writeText(session.room_code)
      setCopied(true)
      setTimeout(() => setCopied(false), 2000)
    } catch { setError('Copy the four-letter code manually to invite a friend.') }
  }

  if (status === 'expired' || status === 'invalid') return <main className="terminal"><Brand /><section className="panel entry-card">
    <Squid className="terminal-squid" sleepy />
    <h2>{status === 'expired' ? 'Room expired' : 'Session unavailable'}</h2><p>{status === 'expired' ? 'This room has ended. Create or join another room to keep playing.' : error || 'This player session is no longer available. Join a room again.'}</p>
    <button className="primary wide" onClick={onExit}>Back to home</button></section></main>
  if (!state) return <main className="terminal"><Brand /><section className="panel entry-card"><h2>Connecting to {session.room_code}…</h2><p>{error || 'Waiting for the room server.'}</p><button className="secondary wide" onClick={onExit}>Cancel</button></section></main>

  const connected = status === 'connected'
  const artist = state.artist_id === session.player_id
  const host = state.host_id === session.player_id
  const round = state.game_id && state.round_id ? { game_id: state.game_id, round_id: state.round_id } : null
  const availableInk = ink ?? state.ink
  const guessed = state.guessed_ids.includes(session.player_id)
  // Use the current phase and player role to decide which actions to enable
  const canGuess = connected && state.phase === 'DRAWING' && state.participating && !artist && !guessed
  const canChat = connected && ['WAITING', 'ROUND_END', 'GAME_OVER'].includes(state.phase)
  const activeGame = ['WORD_SELECTION', 'DRAWING', 'ROUND_END'].includes(state.phase)
  const artistName = state.players.find(p => p.id === state.artist_id)?.name ?? 'Artist'

  function submitChat(event: FormEvent) {
    event.preventDefault()
    if (!message.trim()) return
    // Guesses and regular chat share the same input
    if (canGuess && round) send({ ...round, type: 'submit_guess', text: message })
    else if (canChat) send({ type: 'send_chat', text: message })
    else return
    setMessage('')
    setHint('')
  }

  function start() {
    setReplayGame(null)
    send({ type: 'start_game' })
  }

  return <main className="room-shell">
    <header className="topbar"><Brand /><div className="room-header"><button className="room-code" onClick={copyCode}>Room <strong>{session.room_code}</strong> <span>{copied ? 'Copied!' : 'Copy'}</span></button>
      <span className={'connection ' + (connected ? 'online' : '')}><i />{connected ? 'Connected' : 'Reconnecting…'}</span><button className="text-button" onClick={leave}>Leave</button></div></header>
    {error && <div role="alert" className="notice error">{error}<button className="text-button" onClick={() => setError('')}>Dismiss</button></div>}
    {!connected && <div className="notice">Connection interrupted. Restoring your session…</div>}
    {state.phase === 'WAITING' && <div className="lobby-layout">
      <section className="panel lobby"><h1>Ready to draw?</h1><p>Share the room code with your friends. You need at least two players to start.</p>
        <button className="invite-code" onClick={copyCode}>{session.room_code}<small>{copied ? 'Copied!' : 'Click to copy invite code'}</small></button>
        {host ? <button className="primary" disabled={!connected || state.players.filter(p => p.connected).length < 2} onClick={start}>Start game</button> : <p className="waiting">Waiting for the host to start…</p>}
        <p className="expiry">Room expires in <Countdown deadline={state.expires_at} offset={clockOffset} /></p>
      </section><PlayerList state={state} self={session.player_id} />
    </div>}
    {activeGame && <>
      <section className="game-heading"><div><p className="eyebrow">Round {state.round_number} of {state.total_rounds}</p><h2>{artist ? 'You are the artist' : artistName + ' is drawing'}</h2></div>
        <div className="phase-label">{state.phase === 'WORD_SELECTION' ? 'Choosing a word' : state.phase === 'ROUND_END' ? 'Round complete' : 'Time remaining'} <Countdown deadline={state.deadline} offset={clockOffset} /></div>
      </section>
      <div className="game-grid">
        <PlayerList state={state} self={session.player_id} />
        <section className="panel stage">
          <InkBottle value={availableInk} max={state.ink_allowance} />
          {artist && state.phase === 'DRAWING' && <p className="word-secret">Draw: <strong>{state.word}</strong></p>}
          <div className="canvas-wrap">
            <DrawingCanvas key={state.round_id} history={history.current} round={round} artist={artist && state.phase === 'DRAWING'}
              enabled={connected && artist && state.phase === 'DRAWING' && availableInk > 0} send={send} />
            {state.phase === 'WORD_SELECTION' && <div className="canvas-overlay"><h2>{artist ? 'Choose a word' : 'Word selection'}</h2>
              {artist && state.word_options ? <div className="word-options">{state.word_options.map(word => <button key={word} className="primary" disabled={!connected} onClick={() => round && send({ ...round, type: 'select_word', word })}>{word}</button>)}</div> : <p>{artistName} is picking a word.</p>}</div>}
            {state.phase === 'ROUND_END' && <div className="round-banner">The word was <strong>{state.word}</strong></div>}
          </div>
          {artist && state.phase === 'DRAWING' && availableInk <= 0 && <p className="word-secret">Out of ink! Guessers can keep guessing.</p>}
          {guessed && <p className="success">You guessed correctly! Wait for the next round.</p>}
        </section>
        <section className="panel chat-panel">
          <div className="panel-title"><h3>Chat & guesses</h3></div>
          <div ref={chatList} className="chat-messages" role="log" aria-label="Room chat">{state.chat.map(item => <div key={item.id} className={item.system ? 'system-message' : 'chat-message'}>{!item.system && <strong>{item.name} </strong>}{item.text}</div>)}</div>
          {hint && <p className="hint" role="status">{hint}</p>}
          <form className="chat-form" onSubmit={submitChat}><input aria-label={canGuess ? 'Your guess' : 'Chat message'} value={message} maxLength={200} onChange={e => setMessage(e.target.value)} disabled={!canChat && !canGuess} placeholder={canGuess ? 'Type your guess…' : canChat ? 'Say something…' : 'Wait for the next round…'} /><button disabled={(!canChat && !canGuess) || !message.trim()} aria-label="Send message">↑</button></form>
        </section>
      </div>
    </>}
    {state.phase === 'GAME_OVER' && (replayOpen && replays ? <Replay rounds={replays} onBack={() => setReplayGame(null)} /> : <section className="panel results">
      <p className="eyebrow">Final results</p><h1>{state.final_scores.filter(p => p.score === state.final_scores[0]?.score).map(p => p.name).join(' & ')} {state.final_scores.filter(p => p.score === state.final_scores[0]?.score).length > 1 ? 'win!' : 'wins!'}</h1>
      <div className="leaderboard">{state.final_scores.map((p, i) => {
        const seat = state.players.findIndex(player => player.id === p.id)
        return <div className="rank-row" key={p.id}><span>{state.final_scores.findIndex(s => s.score === p.score) + 1}</span><PlayerAvatar seat={seat >= 0 ? seat : i} /><strong>{p.name}</strong><strong>{p.score} pts</strong></div>
      })}</div>
      <div className="result-actions"><button className="secondary" disabled={!connected} onClick={() => { if (state.game_id && send({ type: 'request_replay', game_id: state.game_id })) setReplayGame(state.game_id) }}>{replayOpen ? 'Loading replay…' : 'Watch replays'}</button>
        {host && <button className="primary" disabled={!connected || state.players.filter(p => p.connected).length < 2} onClick={start}>Play again</button>}</div>
      <PlayerList state={state} self={session.player_id} />
    </section>)}
    {(state.phase === 'WAITING' || state.phase === 'GAME_OVER') && !replayOpen && <section className="panel lobby-chat"><h3>Room chat</h3><div ref={chatList} className="lobby-messages" role="log">{state.chat.map(item => <p key={item.id}><strong>{item.name}: </strong>{item.text}</p>)}</div><form className="chat-form" onSubmit={submitChat}><input value={message} onChange={e => setMessage(e.target.value)} maxLength={200} disabled={!canChat} aria-label="Room chat message" placeholder="Say something…" /><button disabled={!canChat || !message.trim()}>Send</button></form></section>}
  </main>
}
