import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { Activity, Copy, ExternalLink, KeyRound, Loader2, PlugZap } from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Switch } from "@/components/ui/switch";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { RadioGroup, RadioGroupItem } from "@/components/ui/radio-group";
import { AlertDialog, AlertDialogAction, AlertDialogCancel, AlertDialogContent, AlertDialogDescription, AlertDialogFooter, AlertDialogHeader, AlertDialogTitle } from "@/components/ui/alert-dialog";
import { PageHeader } from "@/components/AdminLayout";
import { Card, Mono } from "@/components/Common";
import { StatusBadge } from "@/components/StatusBadge";
import { api, errMsg } from "@/lib/api";
import { dt, money } from "@/lib/format";

// The label never shrinks, so it stays on one line. The value shrinks (min-w-0) and breaks
// (break-all), so a long URL or IP list wraps inside the card instead of spilling past its edge.
const Stat = ({ label, children }) => (
  <div className="flex items-center justify-between gap-4 py-2 border-b border-slate-100 last:border-0 text-sm"><span className="text-slate-500 shrink-0">{label}</span><span className="min-w-0 text-right break-all">{children}</span></div>
);

function ConfigureDialog({ gw, onClose, onSaved }) {
  const [form, setForm] = useState({ merchant_no: "", api_key: "", callback_pub_key: "", channel_no: "", channel_no_payout: "", sign_salt: "", base_url: "", callback_ips: "" });
  const [saving, setSaving] = useState(false);
  useEffect(() => { if (gw) setForm({ merchant_no: "", api_key: "", callback_pub_key: "", channel_no: "", channel_no_payout: "", sign_salt: "", base_url: gw.base_url || gw.default_base_url || "", callback_ips: (gw.callback_ips || []).join(", ") }); }, [gw]);
  if (!gw) return null;
  const ap = gw.provider === "astropay";
  const set = (k) => (e) => setForm((p) => ({ ...p, [k]: e.target.value }));
  const save = async () => {
    setSaving(true);
    try { await api.post(`/admin/gateways/${gw.id}/configure`, form); toast.success("Credentials saved"); onSaved(); onClose(); } catch (e) { toast.error(errMsg(e)); } finally { setSaving(false); }
  };
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent data-testid="gateway-configure-dialog">
        <DialogHeader>
          <DialogTitle>Configure {gw.name}</DialogTitle>
          <DialogDescription>Saved encrypted in the database only. They are never written to the code or shown again.</DialogDescription>
        </DialogHeader>
        <div className="space-y-3">
          <div><Label>{ap ? "Merchant Key" : gw.provider === "collapay" ? "Merchant ID (app_id)" : gw.provider === "silkpay" || gw.provider === "ylpayys" || gw.provider === "xfnnn" || gw.provider === "amberpay" ? "Merchant ID" : gw.provider === "inpay" || gw.provider === "hellopay" ? "Merchant code" : "Merchant number"}</Label><Input value={form.merchant_no} onChange={set("merchant_no")} placeholder={gw.merchant_no_masked || ""} autoComplete="off" data-testid="gateway-config-merchant-input" /></div>
          <div><Label>{ap ? "Secret Key" : gw.provider === "collapay" ? "Merchant secret (apiSecret)" : gw.provider === "silkpay" ? "Secret" : gw.provider === "inpay" ? "Merchant key" : gw.provider === "hellopay" ? "AES key (16 characters)" : gw.provider === "rwpaypro" ? "DSA private key (base64, 1024-bit)" : gw.provider === "ylpayys" || gw.provider === "xfnnn" ? "Merchant key" : "API key"}</Label><Input type="password" value={form.api_key} onChange={set("api_key")} placeholder={gw.stored_in_panel ? "Leave blank to keep the saved key" : ""} autoComplete="new-password" data-testid="gateway-config-key-input" /></div>
          <div><Label>Base URL</Label><Input value={form.base_url} onChange={set("base_url")} placeholder="https://" data-testid="gateway-config-baseurl-input" /></div>
          {gw.provider === "rwpaypro" && <div><Label>RWPayPro callback public key (base64)</Label><Input value={form.callback_pub_key} onChange={set("callback_pub_key")} placeholder={gw.stored_in_panel ? "Leave blank to keep the saved key" : "MIIBuDCCASwGByqGSM44..."} data-testid="gateway-config-callback-pubkey-input" /><p className="mt-1 text-[11px] text-slate-500">The public key RWPayPro issued for verifying their callbacks. Your signing key is separate.</p></div>}
          {gw.provider === "arunpay" && <div><Label>Collection channel number</Label><Input value={form.channel_no} onChange={set("channel_no")} placeholder="1111" data-testid="gateway-config-channel-input" /><p className="mt-1 text-[11px] text-slate-500">1111 on test, 2222 is the payment (payout) channel. Sent as channelNo on every collection order.</p></div>}
          {gw.provider === "ylpayys" && <>
            <div><Label>Collection (pay-in) channel ID</Label><Input value={form.channel_no} onChange={set("channel_no")} placeholder="3021" data-testid="gateway-config-channel-input" /><p className="mt-1 text-[11px] text-slate-500">综合代收 channel ID, sent as productId on every pay-in order (3021 for this account).</p></div>
            <div><Label>Payout channel ID</Label><Input value={form.channel_no_payout} onChange={set("channel_no_payout")} placeholder="3020" data-testid="gateway-config-channel-payout-input" /><p className="mt-1 text-[11px] text-slate-500">综合代付 channel ID, sent as productId on every payout (3020 for this account; defaults to 3020 when left blank).</p></div>
          </>}
          {gw.needs_sign_salt && <div><Label>Sign salt (32 characters)</Label><Input type="password" value={form.sign_salt} onChange={set("sign_salt")} placeholder={gw.stored_in_panel ? "Leave blank to keep the saved salt" : ""} autoComplete="new-password" data-testid="gateway-config-sign-salt-input" /></div>}
          {gw.default_callback_ips && <div><Label>Allowed callback IPs</Label><Input value={form.callback_ips} onChange={set("callback_ips")} placeholder={gw.default_callback_ips.join(", ")} data-testid="gateway-config-callback-ips-input" /><p className="mt-1 text-[11px] text-slate-500">Callbacks from any other IP are rejected. Separate several IPs with commas.</p></div>}
        </div>
        <DialogFooter>
          <Button variant="outline" onClick={onClose} data-testid="gateway-config-cancel">Cancel</Button>
          <Button onClick={save} disabled={saving || !form.merchant_no} className="bg-[#0353a4] hover:bg-[#02366d]" data-testid="gateway-config-save">{saving && <Loader2 className="h-3.5 w-3.5 mr-1.5 animate-spin" />}Save</Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

function GatewayCard({ gw, reload, onConfigure }) {
  const [testing, setTesting] = useState(false);
  const [test, setTest] = useState(null);
  const webhook = `${process.env.REACT_APP_BACKEND_URL}${gw.webhook_path}`;
  const patch = async (body) => {
    try { await api.patch(`/admin/gateways/${gw.id}/status`, body); toast.success("Gateway updated"); reload(); } catch (e) { toast.error(errMsg(e)); }
  };
  const runTest = async () => {
    setTesting(true);
    try {
      const { data } = await api.post(`/admin/gateways/${gw.id}/test`);
      setTest(data);
      data.ok ? toast.success(`Connected (${data.latency_ms} ms)`) : toast.error(`Connection failed: ${data.error}`);
      reload();
    } catch (e) { toast.error(errMsg(e)); } finally { setTesting(false); }
  };
  const bal = test?.balance?.balances?.[0];
  return (
    <Card className={`p-5 ${gw.is_active ? "ring-2 ring-[#0353a4]/40" : ""}`} data-testid={`gateway-card-${gw.id}`}>
      <div className="flex items-start justify-between gap-3">
        <div>
          <div className="text-[11px] uppercase tracking-[0.16em] text-slate-400">Gateway {gw.slot}</div>
          <div className="text-lg font-semibold mt-0.5" data-testid={`gateway-name-${gw.id}`}>{gw.name}</div>
        </div>
        <div className="flex items-center gap-2">
          {gw.is_active && <span className="rounded-full bg-[#0353a4] text-white text-[10px] font-bold tracking-wider px-2.5 py-1" data-testid={`gateway-active-badge-${gw.id}`}>ACTIVE</span>}
          <Switch checked={!!gw.enabled} disabled={!gw.integrated} onCheckedChange={(v) => patch({ enabled: v })} data-testid={`gateway-enabled-switch-${gw.id}`} />
        </div>
      </div>
      <p className="text-xs text-slate-500 mt-2 leading-relaxed">{gw.notes}</p>
      <div className="mt-4">
        <Stat label="Gateway status"><StatusBadge status={gw.enabled ? "ACTIVE" : "INACTIVE"} testId={`gateway-status-${gw.id}`} /></Stat>
        <Stat label="Configuration"><StatusBadge status={gw.config_status} testId={`gateway-config-status-${gw.id}`} /></Stat>
        <Stat label="API connection"><StatusBadge status={gw.api_status || "UNKNOWN"} testId={`gateway-api-status-${gw.id}`} /></Stat>
        <Stat label="Last successful check"><span className="text-xs">{dt(gw.last_success_at)}</span></Stat>
        {gw.last_error && <Stat label="Last error"><span className="text-xs text-red-700 max-w-[220px] text-right" data-testid={`gateway-last-error-${gw.id}`}>{gw.last_error}</span></Stat>}
        <Stat label="Pay-In available"><Switch checked={!!gw.payin_enabled} disabled={!gw.integrated} onCheckedChange={(v) => patch({ payin_enabled: v })} data-testid={`gateway-payin-switch-${gw.id}`} /></Stat>
        <Stat label="Payout available"><Switch checked={!!gw.payout_enabled} disabled={!gw.integrated} onCheckedChange={(v) => patch({ payout_enabled: v })} data-testid={`gateway-payout-switch-${gw.id}`} /></Stat>
        <Stat label="Methods"><span className="text-xs">{[...(gw.payin_methods || []).map((m) => `In: ${m}`), ...(gw.payout_methods || []).map((m) => `Out: ${m}`)].join(" · ") || "—"}</span></Stat>
        <Stat label="Transactions"><span className="text-xs tnum">{gw.payin_count} pay-ins · {gw.payout_count} payouts</span></Stat>
        {gw.base_url && <Stat label="Base URL"><Mono>{gw.base_url}</Mono></Stat>}
        {gw.merchant_no_masked && <Stat label="Merchant"><Mono>{gw.merchant_no_masked}</Mono></Stat>}
        {gw.callback_ips?.length > 0 && <Stat label="Callback IPs"><span data-testid={`gateway-callback-ips-${gw.id}`}><Mono>{gw.callback_ips.join(", ")}</Mono></span></Stat>}
      </div>
      {gw.integrated && (
        <div className="mt-3 rounded-md bg-slate-50 border border-slate-200 p-2.5">
          <div className="text-[10px] uppercase tracking-wider text-slate-400 mb-1">Webhook (notify) URL — set automatically on each order</div>
          <div className="flex items-center gap-2"><Mono className="truncate">{webhook}</Mono>
            <button onClick={() => { navigator.clipboard.writeText(webhook); toast.success("Copied"); }} className="text-slate-400 hover:text-[#0353a4]"><Copy className="h-3.5 w-3.5" /></button></div>
        </div>
      )}
      {bal && <div className="mt-3 text-xs text-emerald-800 bg-emerald-50 border border-emerald-200 rounded-md p-2.5" data-testid={`gateway-balance-${gw.id}`}>Merchant balance: {money(bal.balance)} · available {money(bal.availableBalance)} · frozen {money(bal.frozenBalance)}</div>}
      <div className="mt-4 flex flex-wrap gap-2">
        <Button size="sm" variant="outline" disabled={!gw.integrated} onClick={() => onConfigure(gw)} data-testid={`gateway-configure-button-${gw.id}`}><KeyRound className="h-3.5 w-3.5 mr-1.5" />Configure</Button>
        <Button size="sm" variant="outline" disabled={!gw.configured || testing} onClick={runTest} data-testid={`gateway-test-button-${gw.id}`}>
          {testing ? <Loader2 className="h-3.5 w-3.5 mr-1.5 animate-spin" /> : <PlugZap className="h-3.5 w-3.5 mr-1.5" />}Test connection</Button>
        <Button size="sm" variant="ghost" asChild><Link to={`/admin/transactions?gateway_id=${gw.id}`} data-testid={`gateway-txns-link-${gw.id}`}><Activity className="h-3.5 w-3.5 mr-1.5" />View transactions</Link></Button>
        {gw.docs_url && <Button size="sm" variant="ghost" asChild><a href={gw.docs_url} target="_blank" rel="noreferrer"><ExternalLink className="h-3.5 w-3.5 mr-1.5" />Docs</a></Button>}
      </div>
    </Card>
  );
}

export default function Gateways() {
  const [gws, setGws] = useState([]);
  const [pending, setPending] = useState(null);
  const [cfg, setCfg] = useState(null);
  const load = useCallback(() => api.get("/admin/gateways").then((r) => setGws(r.data)).catch((e) => toast.error(errMsg(e))), []);
  useEffect(() => { load(); }, [load]);
  const active = gws.find((g) => g.is_active);
  const switchTo = async () => {
    try { await api.patch("/admin/gateways/active", { gateway_id: pending.id }); toast.success(`${pending.name} is now the default payout gateway`); load(); } catch (e) { toast.error(errMsg(e)); } finally { setPending(null); }
  };
  return (
    <div>
      <PageHeader title="Payment Gateway Management" subtitle="Every enabled gateway with Pay-In switched on is shown to users as its own payment box. Payouts are sent by admins only, from any gateway with Payout switched on; the one selected below is the default." />
      <Card className="p-5 mb-5" data-testid="active-gateway-selector">
        <div className="text-sm font-semibold mb-3">Default payout gateway</div>
        <RadioGroup value={active?.id || ""} onValueChange={(v) => setPending(gws.find((g) => g.id === v))} className="flex flex-col sm:flex-row gap-3">
          {gws.map((g) => (
            <label key={g.id} className={`flex items-center gap-3 rounded-lg border px-4 py-3 cursor-pointer transition-colors ${g.is_active ? "border-[#0353a4] bg-[#e9f2fb]" : "border-slate-200 hover:bg-slate-50"} ${!g.integrated ? "opacity-50 cursor-not-allowed" : ""}`}>
              <RadioGroupItem value={g.id} disabled={!g.integrated} data-testid={`active-gateway-radio-${g.id}`} />
              <div><div className="font-medium text-sm">{g.name}</div><div className="text-xs text-slate-500">{g.integrated ? (g.enabled ? "Enabled" : "Disabled") : "Not integrated"}</div></div>
            </label>
          ))}
        </RadioGroup>
        {active && (!active.enabled || !active.configured) && (
          <p className="mt-3 text-xs text-amber-800" data-testid="active-gateway-warning">The payout gateway is {!active.configured ? "not configured" : "disabled"} — new Payouts will be rejected with a clear error. No automatic fallback to another gateway is performed.</p>
        )}
      </Card>
      <div className="grid lg:grid-cols-2 gap-5">
        {gws.map((g) => <GatewayCard key={g.id} gw={g} reload={load} onConfigure={setCfg} />)}
      </div>
      <ConfigureDialog gw={cfg} onClose={() => setCfg(null)} onSaved={load} />
      <AlertDialog open={!!pending} onOpenChange={(o) => !o && setPending(null)}>
        <AlertDialogContent data-testid="switch-gateway-dialog">
          <AlertDialogHeader>
            <AlertDialogTitle>Make {pending?.name} the default payout gateway?</AlertDialogTitle>
            <AlertDialogDescription>{pending?.name} will be pre-selected for new payouts. You can still pick another gateway on each payout. This change is recorded in the audit log.</AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel data-testid="switch-gateway-cancel">Cancel</AlertDialogCancel>
            <AlertDialogAction onClick={switchTo} className="bg-[#0353a4] hover:bg-[#02366d]" data-testid="switch-gateway-confirm">Switch gateway</AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </div>
  );
}
