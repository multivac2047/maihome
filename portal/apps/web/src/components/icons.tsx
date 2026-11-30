/* Inline SVG icons. Emoji rendered as tofu boxes on the deployment machine —
   an icon that depends on a font the host may not have is not an icon. */
const s = { width: 14, height: 14, viewBox: '0 0 16 16', fill: 'none',
            stroke: 'currentColor', strokeWidth: 1.6,
            strokeLinecap: 'round' as const, strokeLinejoin: 'round' as const }

export const LockIcon = () => (
  <svg {...s} aria-hidden="true" className="icon">
    <rect x="3" y="7" width="10" height="7" rx="1.6" />
    <path d="M5.5 7V5a2.5 2.5 0 0 1 5 0v2" />
  </svg>
)
export const InfoIcon = () => (
  <svg {...s} aria-hidden="true" className="icon">
    <circle cx="8" cy="8" r="6.2" /><path d="M8 7.4v3.4M8 5.4h.01" />
  </svg>
)
export const WarnIcon = () => (
  <svg {...s} aria-hidden="true" className="icon">
    <path d="M8 2.2 14.4 13.4H1.6z" /><path d="M8 6.4v3M8 11.4h.01" />
  </svg>
)
export const SearchIcon = () => (
  <svg {...s} aria-hidden="true" className="icon">
    <circle cx="7" cy="7" r="4.4" /><path d="m10.4 10.4 3.2 3.2" />
  </svg>
)
export const ArrowIcon = () => (
  <svg {...s} aria-hidden="true" className="icon">
    <path d="M3 8h10M9 4l4 4-4 4" />
  </svg>
)
