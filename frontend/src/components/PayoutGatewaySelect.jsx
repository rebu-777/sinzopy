import { useEffect, useState } from "react";
import { Label } from "@/components/ui/label";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { api } from "@/lib/api";
import { money } from "@/lib/format";

export function usePayoutGateways() {
  const [gws, setGws] = useState(null);
  const [gwId, setGwId] = useState("");
  useEffect(() => {
    api.get("/admin/payout-gateways").then((r) => {
      setGws(r.data);
      setGwId((r.data.find((g) => g.is_default) || r.data[0])?.id || "");
    }).catch(() => setGws([]));
  }, []);
  return { gws, gwId, setGwId, gw: (gws || []).find((g) => g.id === gwId) };
}

export function PayoutGatewaySelect({ gws, gwId, setGwId }) {
  const [bal, setBal] = useState(null);
  useEffect(() => {
    setBal(null);
    if (!gwId) return undefined;
    let live = true;
    api.get(`/admin/payout-gateways/${gwId}/balance`).then((r) => live && setBal(r.data)).catch(() => live && setBal({ ok: false, error: "Could not load balance" }));
    return () => { live = false; };
  }, [gwId]);
  if (gws && gws.length === 0) {
    return <div className="rounded-md border border-amber-200 bg-amber-50 p-3 text-xs text-amber-900" data-testid="payout-gateway-warning">No gateway is ready for payouts. Enable and configure one in Gateway Management.</div>;
  }
  return (
    <div className="space-y-1.5">
      <Label className="text-xs">Send from gateway</Label>
      <Select value={gwId} onValueChange={setGwId}>
        <SelectTrigger data-testid="payout-gateway-select"><SelectValue placeholder="Select gateway" /></SelectTrigger>
        <SelectContent>
          {(gws || []).map((g) => <SelectItem key={g.id} value={g.id} data-testid={`payout-gateway-option-${g.id}`}>{g.name}{g.is_default ? " (default)" : ""}</SelectItem>)}
        </SelectContent>
      </Select>
      {gwId && (
        <p className={`text-[11px] ${bal && !bal.ok ? "text-red-700" : "text-slate-500"}`} data-testid="payout-gateway-balance">
          {!bal ? "Checking balance…" : bal.ok ? `Available balance ${money(bal.available)} · total ${money(bal.balance)}` : `Balance unavailable: ${bal.error}`}
        </p>
      )}
    </div>
  );
}
