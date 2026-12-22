import type { CSSProperties } from 'react'

const squidColors = ['#ff8276', '#5bd9c0', '#ffd15d', '#86b8ff', '#ffaad8']

export function Squid({ color = squidColors[0], className = '', sleepy = false }: {
  color?: string; className?: string; sleepy?: boolean
}) {
  return <span className={'squid ' + className + (sleepy ? ' sleepy' : '')} style={{ '--squid-color': color } as CSSProperties} aria-hidden="true">
    <span className="squid-tentacle tentacle-one" />
    <span className="squid-tentacle tentacle-two" />
    <span className="squid-tentacle tentacle-three" />
    <span className="squid-tentacle tentacle-four" />
    <span className="squid-body">
      <span className="squid-shine" />
      <span className="squid-eye eye-left"><i /></span>
      <span className="squid-eye eye-right"><i /></span>
      <span className="squid-cheek cheek-left" />
      <span className="squid-cheek cheek-right" />
      <span className="squid-mouth" />
    </span>
  </span>
}

export function Brand() {
  return <div className="brand"><Squid className="brand-squid" /><span>inkling</span></div>
}

export function PlayerAvatar({ seat, disconnected = false }: { seat: number; disconnected?: boolean }) {
  const index = seat % squidColors.length
  return <span className={'avatar avatar-' + index}><Squid color={squidColors[index]} sleepy={disconnected} /></span>
}

export function InkBottle({ value, max }: { value: number; max: number }) {
  const percent = max > 0 ? Math.max(0, Math.min(100, value / max * 100)) : 0
  return <div className={'ink-section' + (percent <= 15 ? ' low-ink' : '')}>
    <div className="ink-bottle" aria-hidden="true">
      <span className="bottle-cap" />
      <span className="bottle-glass"><span className="bottle-liquid" style={{ height: percent + '%' }} /><span className="bottle-label">INK</span></span>
    </div>
    <div className="ink-details">
      <div className="ink-numbers"><strong>{percent === 0 ? 'Out of ink!' : 'Ink remaining'}</strong><span>{Math.floor(value).toLocaleString()} / {max.toLocaleString()}</span></div>
      <progress max={max} value={value} aria-label="Ink remaining" />
    </div>
  </div>
}
