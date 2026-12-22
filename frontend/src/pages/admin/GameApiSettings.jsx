import { useEffect, useState } from "react";
import { toast } from "sonner";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Button } from "@/components/ui/button";
import { PageHeader } from "@/components/AdminLayout";
import { Card } from "@/components/Common";
import { api, errMsg } from "@/lib/api";

export default function GameApiSettings() {
  const [c, setC] = useState(null);
  const [f, setF] = useState({ server_url: "", agency_uid: "", aes_key: "", currency: "", lang: "en", player_prefix: "" });
  const [busy, setBusy] = useState(false);
  const apply = (d) => { setC(d); setF({ server_url: d.server_url || "", agency_uid: "", aes_key: "", currency: d.currency || "", lang: d.lang || "en", player_prefix: d.player_prefix || "" }); };
  useEffect(() => { api.get("/admin/game-api").then((r) => apply(r.data)).catch((e) => toast.error(errMsg(e))); }, []);
  const save = async () => {
    setBusy(true);
    try { const { data } = await api.put("/admin/game-api", f); apply(data); toast.success("Game API saved"); } catch (e) { toast.error(errMsg(e)); } finally { setBusy(false); }
  };
  const test = async () => {
    try { const { data } = await api.post("/admin/game-api/test"); data.ok ? toast.success(`Connected: ${data.providers} studios, ${data.games} games`) : toast.error(`Game API: ${data.message}`); } catch (e) { toast.error(errMsg(e)); }
  };
  const fld = (k, l, ph, type = "text") => (
    <div className="space-y-1.5"><Label className="text-xs">{l}</Label><Input type={type} data-testid={`gameapi-${k}`} placeholder={ph} value={f[k]} onChange={(e) => setF({ ...f, [k]: e.target.value })} /></div>
  );
  return (
    <div className="max-w-3xl">
      <PageHeader title="Game API Settings" subtitle="Credentials for the game provider. Used for launching games, player callbacks and syncing the catalog." />
      {c && (
        <Card className="p-6 space-y-5" data-testid="game-api-card">
          <div>
            <h2 className="font-semibold">Provider connection</h2>
            <p className="text-xs text-slate-500 mt-1">Status: {c.configured ? `configured for ${c.server_url} (agency ${c.agency_uid_masked}); use Test connection to verify` : "not configured, sample games are shown"}. Secrets are encrypted and never shown again.</p>
          </div>
          <div className="grid sm:grid-cols-2 gap-4">
            {fld("server_url", "Server URL", "https://your-game-server")}
            {fld("agency_uid", "Agency ID", c.agency_uid_masked ? `Saved (${c.agency_uid_masked}) – type to replace` : "agency_uid")}
            {fld("aes_key", "AES key", c.aes_key_set ? "Saved – type to replace" : "aes_key", "password")}
            {fld("currency", "Currency (optional)", "e.g. INR")}
            {fld("lang", "Language", "en")}
            {fld("player_prefix", "Player account prefix", "given by the game provider, e.g. h388d8")}
          </div>
          <div className="flex gap-3">
            <Button onClick={save} disabled={busy} className="bg-[#7C3AED] hover:bg-[#6D28D9]" data-testid="gameapi-save">{busy ? "Saving…" : "Save"}</Button>
            <Button variant="outline" onClick={test} disabled={!c.configured} data-testid="gameapi-test">Test connection</Button>
          </div>
        </Card>
      )}
    </div>
  );
}
