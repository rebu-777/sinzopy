const STYLES = {
  SUCCESS: "bg-emerald-50 text-emerald-800 ring-emerald-200",
  ACTIVE: "bg-emerald-50 text-emerald-800 ring-emerald-200",
  CONNECTED: "bg-emerald-50 text-emerald-800 ring-emerald-200",
  CONFIGURED: "bg-emerald-50 text-emerald-800 ring-emerald-200",
  PENDING: "bg-blue-50 text-blue-800 ring-blue-200",
  PROCESSING: "bg-blue-50 text-blue-800 ring-blue-200",
  INITIATED: "bg-blue-50 text-blue-800 ring-blue-200",
  CREATED: "bg-slate-100 text-slate-600 ring-slate-200",
  UNKNOWN: "bg-slate-100 text-slate-600 ring-slate-200",
  INACTIVE: "bg-slate-100 text-slate-600 ring-slate-200",
  NOT_CONFIGURED: "bg-amber-50 text-amber-800 ring-amber-200",
  NOT_INTEGRATED: "bg-slate-100 text-slate-600 ring-slate-200",
  APPROVED: "bg-emerald-50 text-emerald-800 ring-emerald-200",
  REQUESTED: "bg-amber-50 text-amber-800 ring-amber-200",
  UNDER_REVIEW: "bg-amber-50 text-amber-800 ring-amber-200",
  REJECTED: "bg-red-50 text-red-800 ring-red-200",
  FAILED: "bg-red-50 text-red-800 ring-red-200",
  ERROR: "bg-red-50 text-red-800 ring-red-200",
  EXPIRED: "bg-red-50 text-red-800 ring-red-200",
  CANCELLED: "bg-red-50 text-red-800 ring-red-200",
  SUSPENDED: "bg-red-50 text-red-800 ring-red-200",
  REFUNDED: "bg-amber-50 text-amber-800 ring-amber-200",
  REVERSED: "bg-amber-50 text-amber-800 ring-amber-200",
};

const DOT = {
  "bg-emerald-50": "bg-emerald-500", "bg-blue-50": "bg-blue-500", "bg-slate-100": "bg-slate-400",
  "bg-red-50": "bg-red-500", "bg-amber-50": "bg-amber-500",
};

export const StatusBadge = ({ status, testId }) => {
  const s = (status || "UNKNOWN").toUpperCase();
  const cls = STYLES[s] || STYLES.UNKNOWN;
  const dot = DOT[cls.split(" ")[0]];
  const pulse = ["PENDING", "PROCESSING", "INITIATED"].includes(s);
  return (
    <span data-testid={testId || `status-${s.toLowerCase()}`}
      className={`inline-flex items-center gap-1.5 rounded-full px-2.5 py-0.5 text-[11px] font-semibold tracking-wide ring-1 ring-inset ${cls}`}>
      <span className={`h-1.5 w-1.5 rounded-full ${dot} ${pulse ? "animate-pulse" : ""}`} />
      {s.replace(/_/g, " ")}
    </span>
  );
};
