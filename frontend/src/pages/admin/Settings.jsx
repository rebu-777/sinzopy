import { useEffect, useState } from "react";
import { toast } from "sonner";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Button } from "@/components/ui/button";
import { PageHeader } from "@/components/AdminLayout";
import { Card } from "@/components/Common";
import { api, errMsg } from "@/lib/api";

const MONEY_FIELDS = [
  ["payin_min", "Pay-In minimum (₹)"], ["payin_max", "Pay-In maximum (₹)"], ["payin_step", "Pay-In +/- step (₹)"],
  ["payout_min", "Payout minimum (₹)"], ["payout_max", "Payout maximum per transaction (₹)"], ["payout_daily_limit", "Payout daily limit (₹)"],
];

export default function SettingsPage() {
  const [s, setS] = useState(null);
  const [busy, setBusy] = useState(false);
  useEffect(() => { api.get("/admin/settings").then((r) => setS({ ...r.data, public_base_url: r.data.public_base_url || "" })).catch((e) => toast.error(errMsg(e))); }, []);
  const save = async () => {
    setBusy(true);
    try {
      const body = Object.fromEntries(MONEY_FIELDS.map(([k]) => [k, s[k]]));
      body.public_base_url = s.public_base_url;
      const { data } = await api.patch("/admin/settings", body);
      setS({ ...data, public_base_url: data.public_base_url || "" });
      toast.success("Settings saved");
    } catch (e) { toast.error(errMsg(e)); } finally { setBusy(false); }
  };
  if (!s) return null;
  return (
    <div className="max-w-3xl">
      <PageHeader title="System Settings" subtitle="Transaction limits are enforced on the server for every request." />
      <Card className="p-6 space-y-6" data-testid="settings-form">
        <div className="grid sm:grid-cols-2 gap-4">
          {MONEY_FIELDS.map(([k, l]) => (
            <div key={k} className="space-y-1.5"><Label className="text-xs">{l}</Label>
              <Input data-testid={`settings-${k}`} inputMode="decimal" className="tnum" value={s[k]} onChange={(e) => /^\d{0,9}(\.\d{0,2})?$/.test(e.target.value) && setS({ ...s, [k]: e.target.value })} /></div>
          ))}
        </div>
        <div className="space-y-1.5">
          <Label className="text-xs">Public application URL (used for gateway webhooks and return links)</Label>
          <Input data-testid="settings-public_base_url" placeholder="Auto-detected from the request when empty — e.g. https://pay.yourdomain.com" value={s.public_base_url} onChange={(e) => setS({ ...s, public_base_url: e.target.value })} />
          <p className="text-xs text-slate-500">Set this to your production HTTPS domain after deployment so webhooks reach the right server.</p>
        </div>
        <Button onClick={save} disabled={busy} className="bg-[#7C3AED] hover:bg-[#6D28D9]" data-testid="settings-save-button">{busy ? "Saving…" : "Save settings"}</Button>
      </Card>
    </div>
  );
}
