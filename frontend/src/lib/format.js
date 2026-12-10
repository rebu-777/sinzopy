import { endOfDay, endOfMonth, startOfDay, startOfMonth, subDays, subMonths } from "date-fns";

const inr = new Intl.NumberFormat("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 });

export function money(v) {
  const n = Number(v || 0);
  return `₹${inr.format(Number.isFinite(n) ? n : 0)}`;
}

export function compactMoney(v) {
  const n = Number(v || 0);
  if (n >= 1e7) return `₹${(n / 1e7).toFixed(2)}Cr`;
  if (n >= 1e5) return `₹${(n / 1e5).toFixed(2)}L`;
  if (n >= 1e3) return `₹${(n / 1e3).toFixed(1)}K`;
  return `₹${n.toFixed(0)}`;
}

export function dt(v) {
  if (!v) return "—";
  return new Date(v).toLocaleString("en-IN", { day: "2-digit", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit" });
}

export const RANGE_PRESETS = [
  { key: "today", label: "Today" },
  { key: "yesterday", label: "Yesterday" },
  { key: "7d", label: "Last 7 Days" },
  { key: "30d", label: "Last 30 Days" },
  { key: "month", label: "This Month" },
  { key: "prev_month", label: "Previous Month" },
  { key: "all", label: "All Time" },
  { key: "custom", label: "Custom Range" },
];

export function rangeFor(key, custom) {
  const n = new Date();
  switch (key) {
    case "today": return [startOfDay(n), endOfDay(n)];
    case "yesterday": return [startOfDay(subDays(n, 1)), endOfDay(subDays(n, 1))];
    case "7d": return [startOfDay(subDays(n, 6)), endOfDay(n)];
    case "30d": return [startOfDay(subDays(n, 29)), endOfDay(n)];
    case "month": return [startOfMonth(n), endOfDay(n)];
    case "prev_month": return [startOfMonth(subMonths(n, 1)), endOfMonth(subMonths(n, 1))];
    case "custom": return custom?.from ? [startOfDay(custom.from), endOfDay(custom.to || custom.from)] : [null, null];
    default: return [null, null];
  }
}

export function rangeParams(key, custom) {
  const [a, b] = rangeFor(key, custom);
  const p = {};
  if (a) p.date_from = a.toISOString();
  if (b) p.date_to = b.toISOString();
  return p;
}
