import happySquid from '../assets/happy-squid.png'
import deadSquid from '../assets/dead-squid.png'
import inkBottle from '../assets/ink-bottle.png'

export function Squid({ className = '', dead = false }: {
  className?: string; dead?: boolean
}) {
  return <img className={'squid ' + className} src={dead ? deadSquid : happySquid} alt="" />
}

export function Brand() {
  return <div className="brand"><Squid className="brand-squid" /><span>inkling</span></div>
}

export function PlayerAvatar({ seat, disconnected = false }: { seat: number; disconnected?: boolean }) {
  const index = seat % 5
  return <span className={'avatar avatar-' + index}><Squid dead={disconnected} /></span>
}

export function InkBottle({ value, max }: { value: number; max: number }) {
  const percent = max > 0 ? Math.max(0, Math.min(100, value / max * 100)) : 0
  return <div className={'ink-section' + (percent <= 15 ? ' low-ink' : '')}>
    <img className="ink-bottle" src={inkBottle} alt="" />
    <div className="ink-details">
      <div className="ink-numbers"><strong>{percent === 0 ? 'Out of ink!' : 'Ink remaining'}</strong><span>{Math.floor(value).toLocaleString()} / {max.toLocaleString()}</span></div>
      <progress max={max} value={value} aria-label="Ink remaining" />
    </div>
  </div>
}
