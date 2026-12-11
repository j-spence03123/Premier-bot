/** The site's mark: two strokes over a baseline, in the bot's blue, text white and win green. */
export function BrandMark() {
  return (
    <svg className="brand-mark" viewBox="0 0 32 32" aria-hidden="true">
      <rect width="32" height="32" rx="7" fill="#1c1b20" />
      <path d="M7 21.5 13.5 9h3L10 21.5z" fill="#a4c2f5" />
      <path d="M15 21.5 21.5 9h3L18 21.5z" fill="#f7f6f8" />
      <rect x="7" y="23" width="18" height="2.4" rx="1.2" fill="#66cf93" />
    </svg>
  );
}
