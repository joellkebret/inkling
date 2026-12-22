import { useEffect, useRef, useState } from 'react'
import type { PointerEvent } from 'react'
import { DrawingHistory, HEIGHT, WIDTH } from '../drawing/canvas'
import type { ClientAction, Point, RoundRef, Stroke } from '../protocol/messages'

const COLORS = ['#22252b', '#e5484d', '#f08c31', '#f5c542', '#38a169', '#33a6b8', '#3970db', '#8656c9', '#ec78ac', '#885b44', '#ffffff']
const SIZES = [1, 2, 4, 8, 12, 18, 24]

function actionId() {
  return Array.from(crypto.getRandomValues(new Uint8Array(16)), byte => byte.toString(16).padStart(2, '0')).join('')
}

type Props = {
  history: DrawingHistory; round: RoundRef | null; artist: boolean; enabled: boolean
  send: (action: ClientAction) => boolean
}

export function DrawingCanvas({ history, round, artist, enabled, send }: Props) {
  const canvas = useRef<HTMLCanvasElement>(null)
  // Keep the active stroke in a ref to avoid re-rendering on every pointer move
  const active = useRef<{ id: string; point: Point; pointer: number; time: number } | null>(null)
  const [color, setColor] = useState(COLORS[0])
  const [width, setWidth] = useState(4)
  const [eraser, setEraser] = useState(false)

  useEffect(() => {
    history.attach(canvas.current)
    return () => history.attach(null)
  }, [history])

  function coordinates(event: PointerEvent<HTMLCanvasElement>): Point {
    // Convert screen coordinates to the fixed 800x600 canvas
    const box = event.currentTarget.getBoundingClientRect()
    return {
      x: Math.max(0, Math.min(WIDTH, (event.clientX - box.left) * WIDTH / box.width)),
      y: Math.max(0, Math.min(HEIGHT, (event.clientY - box.top) * HEIGHT / box.height)),
    }
  }

  function segment(start: Point, end: Point, strokeId: string) {
    if (!round || !enabled) return
    const id = actionId()
    const stroke: Stroke = { kind: eraser ? 'erase' : 'draw', stroke_id: strokeId, start, end, color, width }
    // Draw locally while waiting for the server to accept or reject the segment
    if (send({ ...round, type: stroke.kind, action_id: id, stroke_id: strokeId, start, end, color, width })) {
      history.optimistic(id, stroke)
    }
  }

  function pointerDown(event: PointerEvent<HTMLCanvasElement>) {
    if (!enabled || active.current || (event.pointerType === 'mouse' && event.button !== 0)) return
    event.currentTarget.setPointerCapture(event.pointerId)
    const point = coordinates(event)
    const id = actionId()
    active.current = { id, point, pointer: event.pointerId, time: performance.now() }
    // A press without movement should still draw a dot
    segment(point, point, id)
  }

  function pointerMove(event: PointerEvent<HTMLCanvasElement>) {
    const stroke = active.current
    if (!stroke || stroke.pointer !== event.pointerId || !enabled) return
    const now = performance.now()
    // Limit how often drawing events are sent to the server
    if (now - stroke.time < 16) return
    const point = coordinates(event)
    if (point.x !== stroke.point.x || point.y !== stroke.point.y) segment(stroke.point, point, stroke.id)
    stroke.point = point
    stroke.time = now
  }

  function finish(event: PointerEvent<HTMLCanvasElement>, finalPoint = false) {
    const stroke = active.current
    if (!stroke || stroke.pointer !== event.pointerId) return
    if (finalPoint && enabled) {
      // Include the last point even if the throttled move event missed it
      const point = coordinates(event)
      if (point.x !== stroke.point.x || point.y !== stroke.point.y) segment(stroke.point, point, stroke.id)
    }
    if (round) send({ ...round, type: 'end_stroke', stroke_id: stroke.id })
    active.current = null
    if (event.currentTarget.hasPointerCapture(event.pointerId)) event.currentTarget.releasePointerCapture(event.pointerId)
  }

  return <div className="drawing-area">
    <canvas ref={canvas} width={WIDTH} height={HEIGHT} className={enabled ? 'canvas can-draw' : 'canvas'}
      aria-label="Shared drawing canvas" onPointerDown={pointerDown} onPointerMove={pointerMove}
      onPointerUp={event => finish(event, true)} onPointerCancel={event => finish(event)}
      onLostPointerCapture={event => finish(event)} />
    {artist && <div className="toolbar" aria-label="Drawing tools">
      <div className="tool-colors" aria-label="Brush colors">
        {COLORS.map(value => <button key={value} title={value} aria-label={'Color ' + value}
          aria-pressed={!eraser && color === value} className={'swatch' + (!eraser && color === value ? ' selected' : '')}
          style={{ backgroundColor: value }} onClick={() => { setColor(value); setEraser(false) }} />)}
      </div>
      <div className="tool-sizes">
        <label htmlFor="brush-size">Size</label>
        <select id="brush-size" value={width} onChange={event => setWidth(Number(event.target.value))}>
          {SIZES.map(size => <option key={size} value={size}>{size}px</option>)}
        </select>
        <button className={eraser ? 'tool active' : 'tool'} aria-pressed={eraser} onClick={() => setEraser(!eraser)}>Eraser</button>
        <button className="tool" disabled={!round} onClick={() => round && send({ ...round, type: 'undo', action_id: actionId() })}>Undo</button>
      </div>
    </div>}
  </div>
}
