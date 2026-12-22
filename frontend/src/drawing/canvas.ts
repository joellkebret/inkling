import type { DrawingEvent, Operation, Stroke } from '../protocol/messages'

export const WIDTH = 800
export const HEIGHT = 600

export function clearCanvas(ctx: CanvasRenderingContext2D) {
  ctx.fillStyle = '#ffffff'
  ctx.fillRect(0, 0, WIDTH, HEIGHT)
}

export function renderStroke(ctx: CanvasRenderingContext2D, stroke: Stroke) {
  const color = stroke.kind === 'erase' ? '#ffffff' : stroke.color
  ctx.strokeStyle = color
  ctx.fillStyle = color
  ctx.lineWidth = stroke.width
  ctx.lineCap = 'round'
  ctx.lineJoin = 'round'
  ctx.beginPath()
  if (stroke.start.x === stroke.end.x && stroke.start.y === stroke.end.y) {
    ctx.arc(stroke.start.x, stroke.start.y, stroke.width / 2, 0, 2 * Math.PI)
    ctx.fill()
  } else {
    ctx.moveTo(stroke.start.x, stroke.start.y)
    ctx.lineTo(stroke.end.x, stroke.end.y)
    ctx.stroke()
  }
}

export function rebuild(ctx: CanvasRenderingContext2D, operations: Operation[]) {
  clearCanvas(ctx)
  const undone = new Set(operations.filter(op => op.kind === 'undo').map(op => op.stroke_id))
  for (const op of operations) {
    if (op.kind !== 'undo' && !undone.has(op.stroke_id)) renderStroke(ctx, op)
  }
}

/** Authoritative and optimistic operations live outside React's render state. */
export class DrawingHistory {
  roundId: string | null = null
  accepted: DrawingEvent[] = []
  pending = new Map<string, Stroke>()
  private context: CanvasRenderingContext2D | null = null

  attach(canvas: HTMLCanvasElement | null) {
    this.context = canvas?.getContext('2d') ?? null
    this.repaint()
  }

  reset(roundId: string | null, events: DrawingEvent[] = []) {
    this.roundId = roundId
    this.accepted = [...events]
    this.pending.clear()
    this.repaint()
  }

  optimistic(id: string, stroke: Stroke) {
    this.pending.set(id, stroke)
    if (this.context) renderStroke(this.context, stroke)
  }

  accept(event: DrawingEvent): boolean {
    if (event.seq <= this.accepted.length) return true
    if (event.seq !== this.accepted.length + 1) return false
    this.accepted.push(event)
    const optimistic = this.pending.delete(event.action_id)
    if (event.kind === 'undo') this.repaint()
    else if (!optimistic && this.context) {
      if (this.pending.size) this.repaint()
      else renderStroke(this.context, event)
    }
    return true
  }

  reject(id: string) {
    if (this.pending.delete(id)) this.repaint()
  }

  private repaint() {
    if (this.context) rebuild(this.context, [...this.accepted, ...this.pending.values()])
  }
}
