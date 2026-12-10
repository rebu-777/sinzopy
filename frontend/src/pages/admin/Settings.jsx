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

function GameApiCard() {
  const [c, setC] = useState(null);
  const [f, setF] = useState({ server_url: "", agency_uid: "", aes_key: "", currency: "", lang: "en", player_prefix: "" });
  const [busy, setBusy] = useState(false);
  const apply = (d) => { setC(d); setF({ server_url: d.server_url || "", agency_uid: "", aes_key: "", currency: d.currency || "", lang: d.lang || "en", player_prefix: d.player_prefix || "" }); };
  useEffect(() => { api.get("/admin/game-api").then((r) => apply(r.data)).catch(() => {}); }, []);
  const save = async () => {
    setBusy(true);
    try { const { data } = await api.put("/admin/game-api", f); apply(data); toast.success("Game API saved"); } catch (e) { toast.error(errMsg(e)); } finally { setBusy(false); }
  };
  const test = async () => {
    try { const { data } = await api.post("/admin/game-api/test"); data.ok ? toast.success(`Connected: ${data.providers} studios, ${data.games} games`) : toast.error(`Game API: ${data.message}`); } catch (e) { toast.error(errMsg(e)); }
  };
  if (!c) return null;
  const fld = (k, l, ph, type = "text") => (
    <div className="space-y-1.5"><Label className="text-xs">{l}</Label><Input type={type} data-testid={`gameapi-${k}`} placeholder={ph} value={f[k]} onChange={(e) => setF({ ...f, [k]: e.target.value })} /></div>
  );
  return (
    <Card className="p-6 space-y-5 mt-6" data-testid="game-api-card">
      <div><h2 className="font-semibold">Game lobby API</h2>
        <p className="text-xs text-slate-500 mt-1">Feeds the studios and games shown on the public home page. Status: {c.configured ? `configured for ${c.server_url} (agency ${c.agency_uid_masked}); use Test connection to verify` : "not configured, sample games are shown"}. Secrets are encrypted and never shown again.</p></div>
      <div className="grid sm:grid-cols-2 gap-4">
        {fld("server_url", "Server URL", "https://your-game-server")}
        {fld("agency_uid", "Agency ID", c.agency_uid_masked ? `Saved (${c.agency_uid_masked}) – type to replace` : "agency_uid")}
        {fld("aes_key", "AES key", c.aes_key_set ? "Saved – type to replace" : "aes_key", "password")}
        {fld("currency", "Currency (optional)", "e.g. INR")}
        {fld("lang", "Language", "en")}
        {fld("player_prefix", "Player account prefix", "given by the game provider, e.g. h388d8")}
      </div>
      <div className="flex gap-3">
        <Button onClick={save} disabled={busy} className="bg-[#0353a4] hover:bg-[#02366d]" data-testid="gameapi-save">{busy ? "Saving…" : "Save"}</Button>
        <Button variant="outline" onClick={test} disabled={!c.configured} data-testid="gameapi-test">Test connection</Button>
      </div>
    </Card>
  );
}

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
        <Button onClick={save} disabled={busy} className="bg-[#0353a4] hover:bg-[#02366d]" data-testid="settings-save-button">{busy ? "Saving…" : "Save settings"}</Button>
      </Card>
      <GameApiCard />
    </div>
  );
}
