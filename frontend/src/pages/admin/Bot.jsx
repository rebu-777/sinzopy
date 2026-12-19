import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { Download, Send, Search, X } from "lucide-react";
import { toast } from "sonner";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Button } from "@/components/ui/button";
import { Switch } from "@/components/ui/switch";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Textarea } from "@/components/ui/textarea";
import { PageHeader } from "@/components/AdminLayout";
import { Card, DateRangeFilter, Mono, Pager } from "@/components/Common";
import { EmptyRow, Td, Th, useGateways, usePaged } from "@/components/TxnFilters";
import { api, errMsg } from "@/lib/api";
import { dt, rangeParams } from "@/lib/format";

const RESULTS = ["CREATED", "SUCCESS", "FAILED", "ERROR", "REJECTED"];
const NONE = "none";

const OnlineBadge = ({ online }) => (
  <span data-testid="bot-online-badge"
    className={`inline-flex items-center gap-1.5 rounded-full px-2.5 py-0.5 text-[11px] font-semibold ring-1 ring-inset ${online ? "bg-emerald-50 text-emerald-800 ring-emerald-200" : "bg-slate-100 text-slate-600 ring-slate-200"}`}>
    <span className={`h-1.5 w-1.5 rounded-full ${online ? "bg-emerald-500 animate-pulse" : "bg-slate-400"}`} />
    {online ? "Online" : "Offline"}
  </span>
);

const ChipList = ({ label, hint, values, onChange, testId }) => {
  const [draft, setDraft] = useState("");
  const add = () => {
    const v = draft.trim();
    if (!v) return;
    if (!values.includes(v)) onChange([...values, v]);
    setDraft("");
  };
  return (
    <div className="space-y-1.5">
      <Label className="text-xs">{label}</Label>
      <div className="flex flex-wrap gap-1.5 min-h-[38px] rounded-md border border-slate-200 bg-white px-2 py-1.5" data-testid={`${testId}-chips`}>
        {values.length === 0 && <span className="text-xs text-slate-400 self-center">{hint}</span>}
        {values.map((v) => (
          <span key={v} className="inline-flex items-center gap-1 rounded bg-slate-100 px-2 py-0.5 font-mono text-[11px] text-slate-700" data-testid={`${testId}-chip-${v}`}>
            {v}
            <button type="button" onClick={() => onChange(values.filter((x) => x !== v))} className="text-slate-400 hover:text-red-600"><X className="h-3 w-3" /></button>
          </span>
        ))}
      </div>
      <div className="flex gap-2">
        <Input data-testid={`${testId}-input`} value={draft} placeholder="e.g. 123456789" onChange={(e) => setDraft(e.target.value)}
          onKeyDown={(e) => { if (e.key === "Enter") { e.preventDefault(); add(); } }} className="h-[38px]" />
        <Button type="button" variant="outline" className="h-[38px]" onClick={add} data-testid={`${testId}-add`}>Add</Button>
      </div>
    </div>
  );
};

const TemplateEditor = ({ label, hint, value, onSave, onReset, saving, testId }) => {
  const [draft, setDraft] = useState(value || "");
  useEffect(() => { setDraft(value || ""); }, [value]);
  const dirty = draft !== (value || "");
  return (
    <div className="space-y-1.5">
      <div className="flex items-center justify-between gap-2">
        <Label className="text-xs">{label}</Label>
        <div className="flex gap-1">
          <Button type="button" variant="ghost" className="h-7 px-2 text-xs" disabled={saving || !dirty}
            onClick={() => onSave(draft)} data-testid={`${testId}-save`}>Save</Button>
          <Button type="button" variant="ghost" className="h-7 px-2 text-xs text-slate-500" disabled={saving}
            onClick={() => { setDraft(""); onReset(); }} data-testid={`${testId}-reset`}>Reset to default</Button>
        </div>
      </div>
      <Textarea className="font-mono text-xs min-h-[120px]" value={draft} onChange={(e) => setDraft(e.target.value)}
        data-testid={`${testId}-input`} spellCheck={false} />
      <p className="text-xs text-slate-500">{hint}</p>
    </div>
  );
};

export default function Bot() {
  const [cfg, setCfg] = useState(null);
  const [saving, setSaving] = useState(false);
  const gateways = useGateways();
  const ready = gateways.filter((g) => g.integrated && g.enabled && g.payin_enabled && g.configured);
  const gwName = Object.fromEntries(gateways.map((g) => [g.id, g.name]));
  const [testChat, setTestChat] = useState("");
  const [testMsg, setTestMsg] = useState("PayGate bot test message");
  const [testing, setTesting] = useState(false);
  const [tokenDraft, setTokenDraft] = useState("");

  const [q, setQ] = useState("");
  const [dq, setDq] = useState("");
  const [result, setResult] = useState("all");
  const [range, setRange] = useState("all");
  const [custom, setCustom] = useState({});
  useEffect(() => { const t = setTimeout(() => setDq(q), 350); return () => clearTimeout(t); }, [q]);
  const params = { ...(dq ? { q: dq } : {}), ...(result !== "all" ? { result } : {}), ...rangeParams(range, custom) };
  const list = usePaged("/admin/bot/logs", params, 30);

  useEffect(() => { api.get("/admin/bot/config").then((r) => setCfg(r.data)).catch((e) => toast.error(errMsg(e))); }, []);

  const patch = async (body) => {
    setSaving(true);
    try { const { data } = await api.patch("/admin/bot/config", body); setCfg(data); toast.success("Bot settings saved"); }
    catch (e) { toast.error(errMsg(e)); } finally { setSaving(false); }
  };

  const sendTest = async () => {
    setTesting(true);
    try {
      const { data } = await api.post("/admin/bot/test", { chat_id: testChat, message: testMsg });
      data.ok ? toast.success("Test message sent") : toast.error(`Telegram: ${data.description || "send failed"}`);
    } catch (e) { toast.error(errMsg(e)); } finally { setTesting(false); }
  };

  const exportCsv = async () => {
    try {
      const res = await api.get("/admin/bot/logs/export", { params, responseType: "blob" });
      const url = URL.createObjectURL(res.data);
      const a = document.createElement("a");
      a.href = url; a.download = "bot_logs.csv"; a.click(); URL.revokeObjectURL(url);
      toast.success("Export downloaded");
    } catch (e) { toast.error(errMsg(e)); }
  };

  if (!cfg) return null;
  const gwSelect = (key, label, testId) => (
    <div className="space-y-1.5">
      <Label className="text-xs">{label}</Label>
      <Select value={cfg[key] || NONE} onValueChange={(v) => patch({ [key]: v === NONE ? null : v })}>
        <SelectTrigger className="h-[38px]" data-testid={testId}><SelectValue /></SelectTrigger>
        <SelectContent>
          <SelectItem value={NONE}>None</SelectItem>
          {ready.map((g) => <SelectItem key={g.id} value={g.id}>{g.name}</SelectItem>)}
        </SelectContent>
      </Select>
    </div>
  );

  return (
    <div>
      <PageHeader title="Telegram Bot" subtitle="Control the PayGate Telegram bot and review what it did.">
        <OnlineBadge online={!!cfg.bot_online} />
      </PageHeader>

      <Card className="p-6 space-y-6" data-testid="bot-config-card">
        <div className="flex items-center justify-between gap-4">
          <div>
            <div className="font-medium text-sm">Bot enabled</div>
            <p className="text-xs text-slate-500 mt-0.5">When off, the bot stays silent for every Telegram message.</p>
          </div>
          <Switch checked={!!cfg.bot_enabled} disabled={saving} onCheckedChange={(v) => patch({ bot_enabled: v })} data-testid="bot-enabled-switch" />
        </div>
        <div className="grid sm:grid-cols-3 gap-4">
          {gwSelect("bot_active_gateway_id", "Bot active gateway (Pay-In)", "bot-active-gateway")}
          {gwSelect("bot_default_gateway_id", "Bot default gateway", "bot-default-gateway")}
          <div className="space-y-1.5">
            <Label className="text-xs">Config poll interval (seconds)</Label>
            <Input inputMode="numeric" className="tnum h-[38px]" data-testid="bot-poll-seconds"
              value={cfg.bot_poll_seconds}
              onChange={(e) => /^\d{0,4}$/.test(e.target.value) && setCfg({ ...cfg, bot_poll_seconds: e.target.value })}
              onBlur={() => Number(cfg.bot_poll_seconds) >= 5 && patch({ bot_poll_seconds: Number(cfg.bot_poll_seconds) })} />
          </div>
        </div>
        <div className="space-y-1.5">
          <Label className="text-xs">Telegram bot token</Label>
          <div className="flex gap-2">
            <Input type="password" className="h-[38px] font-mono" data-testid="bot-token-input"
              placeholder={cfg.bot_telegram_token_set ? "Token is set — enter a new one to replace, or leave blank" : "123456:ABC-DEF… (from @BotFather)"}
              value={tokenDraft} onChange={(e) => setTokenDraft(e.target.value)} />
            <Button type="button" variant="outline" className="h-[38px] whitespace-nowrap" disabled={!tokenDraft.trim() || saving}
              onClick={() => { patch({ bot_telegram_token: tokenDraft.trim() }); setTokenDraft(""); }} data-testid="bot-token-save">Save token</Button>
            {cfg.bot_telegram_token_set && (
              <Button type="button" variant="ghost" className="h-[38px] text-red-600 whitespace-nowrap" disabled={saving}
                onClick={() => patch({ bot_telegram_token: "" })} data-testid="bot-token-clear">Clear</Button>
            )}
          </div>
          <p className="text-xs text-slate-500" data-testid="bot-token-status">
            {cfg.bot_telegram_token_set
              ? "A token is configured (stored encrypted in settings). The bot picks it up from the backend."
              : "No token set — set it here, or add TELEGRAM_BOT_TOKEN to the server env as a fallback."}
          </p>
        </div>
        <div className="grid sm:grid-cols-2 gap-4">
          <ChipList label="Allowed Telegram user IDs" hint="Empty = nobody (users must be listed)" testId="bot-user-ids"
            values={cfg.bot_allowed_user_ids} onChange={(v) => patch({ bot_allowed_user_ids: v })} />
          <ChipList label="Allowed chat IDs (groups)" hint="Empty = all groups" testId="bot-chat-ids"
            values={cfg.bot_allowed_chat_ids} onChange={(v) => patch({ bot_allowed_chat_ids: v })} />
        </div>
        <div className="space-y-2">
          <div>
            <Label className="text-xs">Gateways in the bot's menu</Label>
            <p className="text-xs text-slate-500 mt-0.5">Hidden gateways stay connected for the dashboard, but don't appear as buttons when the bot asks "Gateway?".</p>
          </div>
          <div className="divide-y divide-slate-100 rounded-md border border-slate-200" data-testid="bot-gateway-list">
            {ready.length === 0 && <p className="px-3 py-2 text-xs text-slate-400">No ready Pay-In gateways.</p>}
            {ready.map((g) => {
              const hidden = (cfg.bot_hidden_gateway_ids || []).includes(g.id);
              return (
                <div key={g.id} className="flex items-center justify-between gap-3 px-3 py-2" data-testid={`bot-gateway-row-${g.id}`}>
                  <span className={`text-sm ${hidden ? "text-slate-400 line-through" : ""}`}>{g.name}</span>
                  <Button type="button" size="sm" variant={hidden ? "outline" : "ghost"} disabled={saving}
                    className={hidden ? "h-7 text-xs" : "h-7 text-xs text-red-600 hover:text-red-700"}
                    onClick={() => patch({ bot_hidden_gateway_ids: hidden
                      ? (cfg.bot_hidden_gateway_ids || []).filter((x) => x !== g.id)
                      : [...(cfg.bot_hidden_gateway_ids || []), g.id] })}
                    data-testid={`bot-gateway-toggle-${g.id}`}>
                    {hidden ? "Show" : "Hide"}
                  </Button>
                </div>
              );
            })}
          </div>
        </div>
      </Card>

      <Card className="p-6 space-y-5 mt-6" data-testid="bot-templates-card">
        <div>
          <h2 className="font-semibold text-sm">Message templates</h2>
          <p className="text-xs text-slate-500 mt-0.5">
            HTML allowed: <Mono>&lt;b&gt; &lt;code&gt; &lt;a href&gt; &lt;tg-emoji emoji-id&gt;</Mono>. Placeholders:
            order: <Mono>{"{order_id} {amount} {upi} {pay_url}"}</Mono> ·
            status/final: <Mono>{"{order_id} {status} {amount} {upi} {utr} {pay_url}"}</Mono>.
            A line with an empty value is dropped. The bot picks changes up within the poll interval.
          </p>
        </div>
        <TemplateEditor label="Order created" testId="tpl-order" saving={saving}
          hint="Sent after /create-order. Must include {order_id} and {amount}."
          value={cfg.bot_msg_order_template}
          onSave={(t) => patch({ bot_msg_order_template: t })}
          onReset={() => patch({ bot_msg_order_template: "" })} />
        <TemplateEditor label="Pending order (still unpaid after 10 min)" testId="tpl-pending" saving={saving}
          hint="Sent when the watched order is still pending after 10 minutes. Must include {order_id}."
          value={cfg.bot_msg_pending_template}
          onSave={(t) => patch({ bot_msg_pending_template: t })}
          onReset={() => patch({ bot_msg_pending_template: "" })} />
        <TemplateEditor label="Status reply (/status)" testId="tpl-status" saving={saving}
          hint="Pending lookups. Must include {order_id}; {status} shows the order status."
          value={cfg.bot_msg_status_template}
          onSave={(t) => patch({ bot_msg_status_template: t })}
          onReset={() => patch({ bot_msg_status_template: "" })} />
        <TemplateEditor label="Final result (success / failed)" testId="tpl-final" saving={saving}
          hint="Sent when the watched order reaches a final status. Must include {order_id} and {status}."
          value={cfg.bot_msg_final_template}
          onSave={(t) => patch({ bot_msg_final_template: t })}
          onReset={() => patch({ bot_msg_final_template: "" })} />
      </Card>

      <Card className="p-6 space-y-4 mt-6" data-testid="bot-test-card">
        <div>
          <h2 className="font-semibold text-sm">Send test message</h2>
          <p className="text-xs text-slate-500 mt-0.5">Checks the Telegram bot token configured here (Admin → Telegram Bot) or in the server env (TELEGRAM_BOT_TOKEN).</p>
        </div>
        <div className="grid sm:grid-cols-[220px_1fr_auto] gap-3 items-end">
          <div className="space-y-1.5"><Label className="text-xs">Chat ID</Label>
            <Input data-testid="bot-test-chat" value={testChat} onChange={(e) => setTestChat(e.target.value)} placeholder="-1001234567890" className="h-[38px]" /></div>
          <div className="space-y-1.5"><Label className="text-xs">Message</Label>
            <Input data-testid="bot-test-message" value={testMsg} onChange={(e) => setTestMsg(e.target.value)} className="h-[38px]" /></div>
          <Button className="h-[38px] bg-[#0353a4] hover:bg-[#02366d]" disabled={testing || !testChat || !testMsg} onClick={sendTest} data-testid="bot-test-send">
            <Send className="h-4 w-4 mr-2" />{testing ? "Sending…" : "Send"}
          </Button>
        </div>
      </Card>

      <Card className="mt-6">
        <div className="flex flex-col lg:flex-row gap-2 p-4 border-b border-slate-200">
          <div className="relative flex-1">
            <Search className="absolute left-3 top-1/2 -translate-y-1/2 h-4 w-4 text-slate-400" />
            <Input className="pl-9 h-[38px]" placeholder="Search order, txn, group, user or error…" value={q} onChange={(e) => setQ(e.target.value)} data-testid="bot-log-search" />
          </div>
          <Select value={result} onValueChange={setResult}>
            <SelectTrigger className="w-[160px] h-[38px]" data-testid="bot-log-result-filter"><SelectValue /></SelectTrigger>
            <SelectContent>
              <SelectItem value="all">All results</SelectItem>
              {RESULTS.map((r) => <SelectItem key={r} value={r}>{r}</SelectItem>)}
            </SelectContent>
          </Select>
          <DateRangeFilter value={range} custom={custom} onChange={(v, c) => { setRange(v); setCustom(c || {}); }} testId="bot-log-range" />
          <Button variant="outline" className="h-[38px]" onClick={exportCsv} data-testid="bot-log-export"><Download className="h-4 w-4 mr-2" />CSV</Button>
        </div>
        <div className="overflow-x-auto">
          <table className="w-full" data-testid="bot-log-table">
            <thead><tr><Th>Time</Th><Th>Group</Th><Th>User</Th><Th>Command</Th><Th>Amount</Th><Th>Gateway</Th><Th>Result</Th><Th>Order ID</Th><Th>Error</Th></tr></thead>
            <tbody className="divide-y divide-slate-100">
              {list.items.length === 0 && <EmptyRow cols={9} loading={list.loading} text="No bot activity yet" />}
              {list.items.map((l) => (
                <tr key={l.id} data-testid={`bot-log-row-${l.id}`}>
                  <Td className="text-slate-500">{dt(l.created_at)}</Td>
                  <Td>{l.chat_title || <Mono>{l.chat_id}</Mono>}</Td>
                  <Td>{l.telegram_username ? `@${l.telegram_username}` : <Mono>{l.telegram_user_id}</Mono>}</Td>
                  <Td><Mono>{l.command}</Mono></Td>
                  <Td className="tnum font-semibold">{l.amount ? `₹${l.amount}` : "—"}</Td>
                  <Td>{gwName[l.gateway_id] || l.gateway_id || "—"}</Td>
                  <Td><span className={`rounded px-2 py-0.5 text-[11px] font-semibold ${l.result === "SUCCESS" || l.result === "CREATED" ? "bg-emerald-50 text-emerald-800" : l.result === "REJECTED" ? "bg-amber-50 text-amber-800" : "bg-red-50 text-red-800"}`}>{l.result}</span></Td>
                  <Td>{l.order_id ? (l.txn_id ? <Link to="/admin/transactions" className="text-[#0353a4] hover:underline"><Mono>{l.order_id}</Mono></Link> : <Mono>{l.order_id}</Mono>) : "—"}</Td>
                  <Td className="max-w-[280px] whitespace-normal text-xs text-slate-600">{l.error || "—"}</Td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <Pager page={list.page} pageSize={list.pageSize} total={list.total} onPage={list.setPage} />
      </Card>
    </div>
  );
}
