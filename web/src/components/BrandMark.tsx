/** The site's mark: two strokes over a baseline, in the brand violet, ink and the win teal. */
export function BrandMark() {
  return (
    <svg className="brand-mark" viewBox="0 0 32 32" aria-hidden="true">
      <rect width="32" height="32" rx="7" fill="#1c1f27" />
      <path d="M7 21.5 13.5 9h3L10 21.5z" fill="#9887ef" />
      <path d="M15 21.5 21.5 9h3L18 21.5z" fill="#e9ebf1" />
      <rect x="7" y="23" width="18" height="2.4" rx="1.2" fill="#1fb3a0" />
    </svg>
  );
}
