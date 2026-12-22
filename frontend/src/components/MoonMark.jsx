import { useId } from "react";

// Moongames brand mark: a crescent whose opening holds a four-point star.
// The crescent is a stroke (not a fill), so it stays legible on any surface;
// the star is filled. Tinted by currentColor, masked with a per-instance id
// (useId) so several marks can share one page safely.
export const MoonMark = ({ className = "h-6 w-6" }) => {
  const maskId = `mm-${useId().replace(/[^a-zA-Z0-9_-]/g, "")}`;
  return (
    <svg viewBox="0 0 24 24" className={className} aria-hidden="true" focusable="false">
      <mask id={maskId}>
        <rect width="24" height="24" fill="#fff" />
        <circle cx="16.4" cy="9.2" r="7.6" fill="#000" />
      </mask>
      <circle cx="11.6" cy="12" r="8.4" fill="currentColor" mask={`url(#${maskId})`} />
      <path d="M19 4.2l.72 1.98 1.98.72-1.98.72L19 9.6l-.72-1.98-1.98-.72 1.98-.72z" fill="currentColor" />
    </svg>
  );
};

export const BrandName = ({ className = "" }) => (
  <span className={className}>Moongames</span>
);
