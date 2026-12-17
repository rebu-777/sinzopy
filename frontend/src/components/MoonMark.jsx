// Moongames brand mark: a crisp crescent moon cut out of a disc.
// Pure component (no clip-path / filter): portable to any container, tinted by `className`.
export const MoonMark = ({ className = "h-6 w-6" }) => (
  <svg viewBox="0 0 24 24" className={className} aria-hidden="true" focusable="false">
    <mask id="mm-crescent">
      <rect width="24" height="24" fill="#fff" />
      <circle cx="16.2" cy="9.2" r="7.4" fill="#000" />
    </mask>
    <circle cx="12" cy="12" r="9" fill="currentColor" mask="url(#mm-crescent)" />
    <circle cx="19.2" cy="18.4" r="1.15" fill="currentColor" opacity="0.6" />
  </svg>
);

export const BrandName = ({ className = "" }) => (
  <span className={className}>Moongames</span>
);
