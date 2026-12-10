import { useEffect, useState } from "react";
import { Area, AreaChart, Bar, BarChart, CartesianGrid, Cell, Legend, Pie, PieChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { ArrowDownLeft, ArrowUpRight, CheckCircle2, Clock, Layers, UserCheck, Users, XCircle } from "lucide-react";
import { toast } from "sonner";
import { PageHeader } from "@/components/AdminLayout";
import { Card, DateRangeFilter } from "@/components/Common";
import { api, errMsg } from "@/lib/api";
import { compactMoney, money, rangeParams } from "@/lib/format";

const C = ["#0353a4", "#0d9488", "#d97706", "#7c3aed", "#b91c1c"];

const Kpi = ({ label, value, icon: Icon, tone = "slate", testId, delay = 0 }) => (
  <Card className="p-4 rise" style={{ animationDelay: `${delay}ms` }} data-testid={testId}>
    <div className="flex items-center justify-between">
      <span className="text-[12px] font-medium text-slate-500">{label}</span>
      <span className={`h-7 w-7 rounded-md grid place-items-center ${{ slate: "bg-slate-100 text-slate-600", blue: "bg-[#e9f2fb] text-[#0353a4]", green: "bg-emerald-50 text-emerald-700", red: "bg-red-50 text-red-700", amber: "bg-amber-50 text-amber-700" }[tone]}`}>
        <Icon className="h-3.5 w-3.5" />
      </span>
    </div>
    <div className="mt-3 text-[22px] font-semibold tnum tracking-tight text-slate-900" data-testid={`${testId}-value`}>{value}</div>
  </Card>
);

const ChartCard = ({ title, children, testId }) => (
  <Card className="p-5" data-testid={testId}>
    <div className="text-sm font-semibold text-slate-800 mb-4">{title}</div>
    <div className="h-64">{children}</div>
  </Card>
);

const tip = { contentStyle: { borderRadius: 8, border: "1px solid #e2e8f0", fontSize: 12 } };

function mergeDaily(pi, po) {
  const m = {};
  pi.forEach((d) => { m[d.date] = { date: d.date, payin: +d.amount, payin_success: +d.success_amount, success: d.success, failed: d.failed, payout: 0, payout_success: 0 }; });
  po.forEach((d) => {
    const r = m[d.date] || { date: d.date, payin: 0, payin_success: 0, success: 0, failed: 0 };
    m[d.date] = { ...r, payout: +d.amount, payout_success: +d.success_amount, success: r.success + d.success, failed: r.failed + d.failed };
  });
  return Object.values(m).sort((a, b) => a.date.localeCompare(b.date)).map((r) => ({ ...r, label: r.date.slice(5) }));
}

export default function Dashboard() {
  const [range, setRange] = useState("30d");
  const [custom, setCustom] = useState({});
  const [d, setD] = useState(null);
  useEffect(() => {
    api.get("/admin/dashboard", { params: { ...rangeParams(range, custom), tz: Intl.DateTimeFormat().resolvedOptions().timeZone } })
      .then((r) => setD(r.data)).catch((e) => toast.error(errMsg(e)));
  }, [range, custom]);

  const s = d?.summary;
  const daily = d ? mergeDaily(d.payin_daily, d.payout_daily) : [];
  const gw = d ? Object.values([...d.payin_by_gateway, ...d.payout_by_gateway].reduce((a, g) => {
    const k = g.gateway || "Unknown";
    a[k] = { name: k, value: (a[k]?.value || 0) + g.count };
    return a;
  }, {})) : [];
  const sf = s ? [{ name: "Successful", value: s.successful_transactions }, { name: "Failed", value: s.failed_transactions }, { name: "Pending", value: s.pending_transactions }] : [];
  const cmp = d ? [{ name: "Pay-In", total: +d.payin.amount, success: +d.payin.success_amount }, { name: "Payout", total: +d.payout.amount, success: +d.payout.success_amount }] : [];

  return (
    <div>
      <PageHeader title="Dashboard" subtitle="All figures are calculated from recorded gateway transactions.">
        <DateRangeFilter value={range} custom={custom} onChange={(v, c) => { setRange(v); setCustom(c || {}); }} testId="dashboard-range" />
      </PageHeader>
      <div className="grid grid-cols-2 md:grid-cols-3 xl:grid-cols-5 gap-3">
        <Kpi testId="kpi-total-transactions" label="Total Transactions" value={s?.total_transactions ?? "—"} icon={Layers} tone="blue" />
        <Kpi testId="kpi-successful-transactions" label="Successful" value={s?.successful_transactions ?? "—"} icon={CheckCircle2} tone="green" delay={30} />
        <Kpi testId="kpi-failed-transactions" label="Failed" value={s?.failed_transactions ?? "—"} icon={XCircle} tone="red" delay={60} />
        <Kpi testId="kpi-pending-transactions" label="Pending" value={s?.pending_transactions ?? "—"} icon={Clock} tone="amber" delay={90} />
        <Kpi testId="kpi-registered-users" label="Registered Users" value={s?.registered_users ?? "—"} icon={Users} delay={120} />
        <Kpi testId="kpi-total-payin" label="Total Pay-In Amount" value={s ? money(s.total_payin_amount) : "—"} icon={ArrowDownLeft} tone="blue" delay={150} />
        <Kpi testId="kpi-success-payin" label="Successful Pay-In Amount" value={s ? money(s.successful_payin_amount) : "—"} icon={ArrowDownLeft} tone="green" delay={180} />
        <Kpi testId="kpi-total-payout" label="Total Payout Amount" value={s ? money(s.total_payout_amount) : "—"} icon={ArrowUpRight} tone="blue" delay={210} />
        <Kpi testId="kpi-success-payout" label="Successful Payout Amount" value={s ? money(s.successful_payout_amount) : "—"} icon={ArrowUpRight} tone="green" delay={240} />
        <Kpi testId="kpi-active-users" label="Active Users" value={s?.active_users ?? "—"} icon={UserCheck} tone="green" delay={270} />
      </div>
      <div className="grid lg:grid-cols-2 gap-4 mt-6">
        <ChartCard title="Daily Pay-In volume" testId="chart-daily-payin">
          <ResponsiveContainer><AreaChart data={daily}><CartesianGrid stroke="#f1f5f9" vertical={false} />
            <XAxis dataKey="label" tick={{ fontSize: 11 }} /><YAxis tickFormatter={compactMoney} tick={{ fontSize: 11 }} width={60} />
            <Tooltip formatter={(v) => money(v)} {...tip} /><Legend wrapperStyle={{ fontSize: 12 }} />
            <Area type="monotone" dataKey="payin" name="Total" stroke="#0353a4" fill="#0353a4" fillOpacity={0.12} />
            <Area type="monotone" dataKey="payin_success" name="Successful" stroke="#0d9488" fill="#0d9488" fillOpacity={0.12} />
          </AreaChart></ResponsiveContainer>
        </ChartCard>
        <ChartCard title="Daily Payout volume" testId="chart-daily-payout">
          <ResponsiveContainer><AreaChart data={daily}><CartesianGrid stroke="#f1f5f9" vertical={false} />
            <XAxis dataKey="label" tick={{ fontSize: 11 }} /><YAxis tickFormatter={compactMoney} tick={{ fontSize: 11 }} width={60} />
            <Tooltip formatter={(v) => money(v)} {...tip} /><Legend wrapperStyle={{ fontSize: 12 }} />
            <Area type="monotone" dataKey="payout" name="Total" stroke="#d97706" fill="#d97706" fillOpacity={0.12} />
            <Area type="monotone" dataKey="payout_success" name="Successful" stroke="#0d9488" fill="#0d9488" fillOpacity={0.12} />
          </AreaChart></ResponsiveContainer>
        </ChartCard>
        <ChartCard title="Successful vs failed transactions" testId="chart-success-failed">
          <ResponsiveContainer><BarChart data={daily}><CartesianGrid stroke="#f1f5f9" vertical={false} />
            <XAxis dataKey="label" tick={{ fontSize: 11 }} /><YAxis allowDecimals={false} tick={{ fontSize: 11 }} width={40} />
            <Tooltip {...tip} /><Legend wrapperStyle={{ fontSize: 12 }} />
            <Bar dataKey="success" name="Successful" fill="#0d9488" radius={[3, 3, 0, 0]} /><Bar dataKey="failed" name="Failed" fill="#b91c1c" radius={[3, 3, 0, 0]} />
          </BarChart></ResponsiveContainer>
        </ChartCard>
        <div className="grid sm:grid-cols-2 gap-4">
          <ChartCard title="Gateway distribution" testId="chart-gateway-distribution">
            {gw.length === 0 ? <div className="h-full grid place-items-center text-sm text-slate-400">No data</div> :
              <ResponsiveContainer><PieChart><Pie data={gw} dataKey="value" nameKey="name" innerRadius={50} outerRadius={80} paddingAngle={2}>
                {gw.map((_, i) => <Cell key={i} fill={C[i % C.length]} />)}</Pie><Tooltip {...tip} /><Legend wrapperStyle={{ fontSize: 12 }} /></PieChart></ResponsiveContainer>}
          </ChartCard>
          <ChartCard title="Status split" testId="chart-status-split">
            {!s || s.total_transactions === 0 ? <div className="h-full grid place-items-center text-sm text-slate-400">No data</div> :
              <ResponsiveContainer><PieChart><Pie data={sf} dataKey="value" nameKey="name" innerRadius={50} outerRadius={80} paddingAngle={2}>
                {["#0d9488", "#b91c1c", "#0353a4"].map((c) => <Cell key={c} fill={c} />)}</Pie><Tooltip {...tip} /><Legend wrapperStyle={{ fontSize: 12 }} /></PieChart></ResponsiveContainer>}
          </ChartCard>
        </div>
        <div className="lg:col-span-2">
          <ChartCard title="Pay-In vs Payout" testId="chart-payin-vs-payout">
            <ResponsiveContainer><BarChart data={cmp} layout="vertical"><CartesianGrid stroke="#f1f5f9" horizontal={false} />
              <XAxis type="number" tickFormatter={compactMoney} tick={{ fontSize: 11 }} /><YAxis type="category" dataKey="name" tick={{ fontSize: 12 }} width={70} />
              <Tooltip formatter={(v) => money(v)} {...tip} /><Legend wrapperStyle={{ fontSize: 12 }} />
              <Bar dataKey="total" name="Total" fill="#0353a4" radius={[0, 3, 3, 0]} /><Bar dataKey="success" name="Successful" fill="#0d9488" radius={[0, 3, 3, 0]} />
            </BarChart></ResponsiveContainer>
          </ChartCard>
        </div>
      </div>
    </div>
  );
}
