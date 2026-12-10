import { useState } from "react";
import { CalendarDays } from "lucide-react";
import { format } from "date-fns";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { Calendar } from "@/components/ui/calendar";
import { Button } from "@/components/ui/button";
import { RANGE_PRESETS } from "@/lib/format";

export const DateRangeFilter = ({ value, custom, onChange, testId = "date-range" }) => {
  const [open, setOpen] = useState(false);
  return (
    <div className="flex items-center gap-2">
      <Select value={value} onValueChange={(v) => { onChange(v, custom); if (v === "custom") setOpen(true); }}>
        <SelectTrigger className="w-[170px] h-[38px] bg-white" data-testid={`${testId}-select`}><SelectValue /></SelectTrigger>
        <SelectContent>
          {RANGE_PRESETS.map((p) => <SelectItem key={p.key} value={p.key} data-testid={`${testId}-option-${p.key}`}>{p.label}</SelectItem>)}
        </SelectContent>
      </Select>
      {value === "custom" && (
        <Popover open={open} onOpenChange={setOpen}>
          <PopoverTrigger asChild>
            <Button variant="outline" className="h-[38px] bg-white" data-testid={`${testId}-custom-trigger`}>
              <CalendarDays className="h-4 w-4 mr-2" />
              {custom?.from ? `${format(custom.from, "dd MMM")} – ${format(custom.to || custom.from, "dd MMM yyyy")}` : "Pick dates"}
            </Button>
          </PopoverTrigger>
          <PopoverContent className="w-auto p-0" align="end">
            <Calendar mode="range" numberOfMonths={2} selected={custom} onSelect={(r) => onChange("custom", r || {})} />
          </PopoverContent>
        </Popover>
      )}
    </div>
  );
};

export const Pager = ({ page, pageSize, total, onPage }) => {
  const pages = Math.max(1, Math.ceil(total / pageSize));
  return (
    <div className="flex items-center justify-between px-4 py-3 border-t border-slate-200 text-sm text-slate-600">
      <span data-testid="pager-summary">{total === 0 ? "No records" : `${(page - 1) * pageSize + 1}–${Math.min(page * pageSize, total)} of ${total}`}</span>
      <div className="flex items-center gap-2">
        <Button size="sm" variant="outline" disabled={page <= 1} onClick={() => onPage(page - 1)} data-testid="pager-prev">Previous</Button>
        <span className="tnum">{page} / {pages}</span>
        <Button size="sm" variant="outline" disabled={page >= pages} onClick={() => onPage(page + 1)} data-testid="pager-next">Next</Button>
      </div>
    </div>
  );
};

export const Card = ({ className = "", children, ...rest }) => (
  <div className={`bg-white border border-slate-200 rounded-lg ${className}`} {...rest}>{children}</div>
);

export const Mono = ({ children, className = "", ...rest }) => <span className={`font-mono text-[12px] ${className}`} {...rest}>{children || "—"}</span>;
