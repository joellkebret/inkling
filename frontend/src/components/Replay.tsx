import { useEffect, useRef, useState } from 'react'
import { HEIGHT, WIDTH, rebuild, renderStroke } from '../drawing/canvas'
import type { ReplayRound } from '../protocol/messages'

export function Replay({ rounds, onBack }: { rounds: ReplayRound[]; onBack: () => void }) {
  const [index, setIndex] = useState(0)
  const [playing, setPlaying] = useState(false)
  const [speed, setSpeed] = useState(1)
  const [time, setTime] = useState(0)
  const canvas = useRef<HTMLCanvasElement>(null)
  const position = useRef(0)
  const cursor = useRef(0)
  const round = rounds[index]

  useEffect(() => {
    const ctx = canvas.current?.getContext('2d')
    if (ctx) rebuild(ctx, [])
  }, [])

  useEffect(() => {
    const ctx = canvas.current?.getContext('2d')
    if (!ctx || !round) return
    let frame = 0
    let previous = performance.now()
    function tick(now: number) {
      const context = ctx!
      position.current = Math.min(round.duration_ms, position.current + (now - previous) * speed)
      previous = now
      while (cursor.current < round.events.length && round.events[cursor.current].elapsed_ms <= position.current) {
        const event = round.events[cursor.current++]
        if (event.kind === 'undo') rebuild(context, round.events.slice(0, cursor.current))
        else renderStroke(context, event)
      }
      setTime(position.current)
      if (position.current < round.duration_ms) frame = requestAnimationFrame(tick)
      else setPlaying(false)
    }
    if (playing) frame = requestAnimationFrame(tick)
    return () => cancelAnimationFrame(frame)
  }, [playing, speed, round])

  function reset(next: number) {
    setPlaying(false)
    setIndex(next)
    position.current = 0
    cursor.current = 0
    setTime(0)
    const ctx = canvas.current?.getContext('2d')
    if (ctx) rebuild(ctx, [])
  }

  function seek(value: number) {
    position.current = value
    cursor.current = round.events.filter(event => event.elapsed_ms <= value).length
    const ctx = canvas.current?.getContext('2d')
    if (ctx) rebuild(ctx, round.events.slice(0, cursor.current))
    setTime(value)
  }

  if (!round) return <section className="panel centered"><p>No completed drawings are available.</p><button onClick={onBack}>Back to results</button></section>
  return <section className="replay panel">
    <div className="section-heading"><div><p className="eyebrow">Round replay</p><h2>{round.word}</h2><p>Drawn by {round.artist}</p></div><button className="secondary" onClick={onBack}>Back to results</button></div>
    <label className="field">Choose round<select value={index} onChange={event => reset(Number(event.target.value))}>
      {rounds.map((item, i) => <option key={item.id} value={i}>Round {item.number} · {item.word}</option>)}
    </select></label>
    <canvas ref={canvas} className="canvas replay-canvas" width={WIDTH} height={HEIGHT} aria-label="Replay drawing" />
    <div className="replay-controls">
      <button onClick={() => { if (position.current >= round.duration_ms) seek(0); setPlaying(!playing) }}>{playing ? 'Pause' : 'Play'}</button>
      <button className="secondary" onClick={() => reset(index)}>Restart</button>
      <input aria-label="Replay position" type="range" min={0} max={Math.max(round.duration_ms, 1)} value={time} onChange={event => seek(Number(event.target.value))} />
      <span>{Math.floor(time / 1000)}s / {Math.ceil(round.duration_ms / 1000)}s</span>
      <select aria-label="Playback speed" value={speed} onChange={event => setSpeed(Number(event.target.value))}>
        {[0.5, 1, 2].map(value => <option key={value} value={value}>{value}×</option>)}
      </select>
    </div>
  </section>
}
