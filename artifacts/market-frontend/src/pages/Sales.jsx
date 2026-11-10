import React, { useEffect, useState, useMemo } from 'react';
import { Card, CardContent } from '../components/ui/card';
import { Input } from '../components/ui/input';
import { Label } from '../components/ui/label';
import {
  Receipt, Calendar, DollarSign, Banknote, Clock,
  TrendingUp, ChevronDown, ChevronUp, Filter, Users, RefreshCw,
  Smartphone, Building2, BarChart3,
} from 'lucide-react';
import api from '../lib/api';
import { Badge } from '../components/ui/badge';

const fmt = (n) => new Intl.NumberFormat('ar-EG', { maximumFractionDigits: 2 }).format(n || 0);

const PAYMENT_LABELS = {
  cash: 'نقداً', jaib: 'جيب', fluusak: 'فلوسك', hasib: 'حاسب',
  banki: 'بنكي', bank_transfer: 'تحويل بنكي', credit: 'آجل',
};

const businessToday = () => new Intl.DateTimeFormat('en-CA', {
  timeZone: 'Asia/Aden',
}).format(new Date());

const WALLET_METHODS  = new Set(['jaib', 'fluusak', 'hasib']);
const BANK_METHODS    = new Set(['banki', 'bank_transfer']);

const STATUS_LABEL = {
  completed: { label: 'مكتملة',  cls: 'bg-emerald-100 text-emerald-700 border-emerald-200' },
  voided:    { label: 'ملغاة',   cls: 'bg-rose-100 text-rose-700 border-rose-200' },
  pending:   { label: 'معلّقة',  cls: 'bg-amber-100 text-amber-700 border-amber-200' },
};

const Sales = () => {
  const today      = businessToday();
  const firstMonth = `${today.slice(0, 7)}-01`;

  const [sales, setSales]         = useState([]);
  const [returns, setReturns]     = useState([]);
  const [dateFrom, setDateFrom]   = useState(today);
  const [dateTo, setDateTo]       = useState(today);
  const [loading, setLoading]     = useState(false);
  const [expandedDay, setExpandedDay] = useState(null);

  const load = async (from = dateFrom, to = dateTo) => {
    setLoading(true);
    try {
      const params = {};
      if (from) params.date_from = from;
      // The API treats a date-only value as the complete business day.
      // Sending a timezone-less datetime here made the sales list empty
      // while the payment-method report still showed the same transactions.
      if (to)   params.date_to   = to;
      const [salesRes, retRes] = await Promise.all([
        api.get('/sales', { params }),
        api.get('/sales-returns', { params: { status: 'approved', date_from: from, date_to: to } })
          .catch(() => ({ data: [] })),
      ]);
      setSales(salesRes.data || []);
      const retData = Array.isArray(retRes.data) ? retRes.data : (retRes.data?.items || []);
      setReturns(retData.filter((r) => r.status === 'approved'));
    } catch (_) {}
    setLoading(false);
  };

  useEffect(() => { load(); /* eslint-disable-next-line */ }, []);

  const setPreset = (from, to) => { setDateFrom(from); setDateTo(to); load(from, to); };

  // ─── KPI calculations ─────────────────────────────────────────────
  const completed    = useMemo(() => sales.filter((s) => s.status === 'completed'), [sales]);
  const totalAmt     = useMemo(() => completed.reduce((s, x) => s + Number(x.total), 0), [completed]);
  const cashAmt      = useMemo(() => completed.filter((s) => s.payment_method === 'cash').reduce((s, x) => s + Number(x.total), 0), [completed]);
  const creditAmt    = useMemo(() => completed.filter((s) => s.payment_method === 'credit').reduce((s, x) => s + Number(x.total), 0), [completed]);
  const walletsAmt   = useMemo(() => completed.filter((s) => WALLET_METHODS.has(s.payment_method)).reduce((s, x) => s + Number(x.total), 0), [completed]);
  const banksAmt     = useMemo(() => completed.filter((s) => BANK_METHODS.has(s.payment_method)).reduce((s, x) => s + Number(x.total), 0), [completed]);
  const returnsAmt   = useMemo(() => returns.reduce((s, x) => s + Number(x.total || 0), 0), [returns]);
  const netAmt       = useMemo(() => totalAmt - returnsAmt, [totalAmt, returnsAmt]);
  const avgAmt       = useMemo(() => completed.length > 0 ? totalAmt / completed.length : 0, [totalAmt, completed]);

  // ─── Group by day ─────────────────────────────────────────────────
  const byDay = useMemo(() => {
    const map = {};
    for (const s of sales) {
      const day = (s.created_at || '').split('T')[0];
      if (!day) continue;
      if (!map[day]) map[day] = { date: day, total: 0, cash: 0, credit: 0, wallets: 0, banks: 0, count: 0, rows: [] };
      if (s.status === 'completed') {
        const t = Number(s.total);
        map[day].total += t;
        map[day].count += 1;
        if (s.payment_method === 'credit') map[day].credit += t;
        else if (s.payment_method === 'cash') map[day].cash += t;
        else if (WALLET_METHODS.has(s.payment_method)) map[day].wallets += t;
        else if (BANK_METHODS.has(s.payment_method)) map[day].banks += t;
      }
      map[day].rows.push(s);
    }
    return Object.values(map).sort((a, b) => b.date.localeCompare(a.date));
  }, [sales]);

  return (
    <div className="p-6 lg:p-8 space-y-6" dir="rtl" data-testid="sales-page">

      {/* ─── Header ─── */}
      <div>
        <h1 className="text-3xl font-bold text-slate-900 flex items-center gap-2">
          <Receipt className="text-emerald-500" /> المبيعات
        </h1>
        <p className="text-slate-500 text-sm mt-1">
          {completed.length} فاتورة — إجمالي: <span className="font-bold text-emerald-600">{fmt(totalAmt)} ر.ي</span>
          {returnsAmt > 0 && (
            <> | صافي: <span className="font-bold text-green-700">{fmt(netAmt)} ر.ي</span></>
          )}
        </p>
      </div>

      {/* ─── المعادلة المحاسبية ─── */}
      {(totalAmt > 0 || returnsAmt > 0) && (
        <div className="bg-gradient-to-l from-slate-800 to-slate-900 text-white rounded-xl px-5 py-3 shadow-lg flex flex-wrap items-center gap-3 text-sm font-medium">
          <span className="text-slate-400 text-xs ml-1">المعادلة:</span>
          <span className="text-emerald-400">{fmt(totalAmt)} ر.ي إجمالي المبيعات</span>
          <span className="text-slate-400">−</span>
          <span className="text-rose-400">{fmt(returnsAmt)} ر.ي مرتجعات</span>
          <span className="text-slate-400">=</span>
          <span className="text-green-400 font-bold text-base">{fmt(netAmt)} ر.ي صافي المبيعات</span>
        </div>
      )}

      {/* ─── KPI Cards Row 1: الإجمالي / المرتجعات / الصافي ─── */}
      <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
        <Card className="overflow-hidden border-0 shadow-md">
          <CardContent className="p-0">
            <div className="bg-gradient-to-br from-emerald-500 to-teal-600 p-4 text-white">
              <DollarSign className="w-6 h-6 mb-2 opacity-80" />
              <p className="text-white/80 text-xs mb-0.5">إجمالي المبيعات</p>
              <p className="text-2xl font-bold" data-testid="sales-total">{fmt(totalAmt)} <span className="text-sm">ر.ي</span></p>
              <p className="text-white/60 text-[10px]">{completed.length} فاتورة</p>
            </div>
          </CardContent>
        </Card>
        <Card className="overflow-hidden border-0 shadow-md">
          <CardContent className="p-0">
            <div className="bg-gradient-to-br from-rose-500 to-pink-600 p-4 text-white">
              <RefreshCw className="w-6 h-6 mb-2 opacity-80" />
              <p className="text-white/80 text-xs mb-0.5">إجمالي المرتجعات</p>
              <p className="text-2xl font-bold" data-testid="sales-returns">{fmt(returnsAmt)} <span className="text-sm">ر.ي</span></p>
              <p className="text-white/60 text-[10px]">{returns.length} مرتجع</p>
            </div>
          </CardContent>
        </Card>
        <Card className="overflow-hidden border-0 shadow-md">
          <CardContent className="p-0">
            <div className="bg-gradient-to-br from-green-600 to-emerald-700 p-4 text-white">
              <TrendingUp className="w-6 h-6 mb-2 opacity-80" />
              <p className="text-white/80 text-xs mb-0.5">صافي المبيعات</p>
              <p className="text-2xl font-bold" data-testid="sales-net">{fmt(netAmt)} <span className="text-sm">ر.ي</span></p>
              <p className="text-white/60 text-[10px]">= الإجمالي − المرتجعات</p>
            </div>
          </CardContent>
        </Card>
      </div>

      {/* ─── KPI Cards Row 2: تفصيل طرق الدفع ─── */}
      <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-5 gap-3">
        <Card className="overflow-hidden border-0 shadow-md">
          <CardContent className="p-0">
            <div className="bg-gradient-to-br from-blue-500 to-blue-600 p-4 text-white">
              <Banknote className="w-5 h-5 mb-1.5 opacity-80" />
              <p className="text-white/80 text-xs mb-0.5">نقدي</p>
              <p className="text-lg font-bold" data-testid="sales-cash">{fmt(cashAmt)} <span className="text-xs">ر.ي</span></p>
            </div>
          </CardContent>
        </Card>
        <Card className="overflow-hidden border-0 shadow-md">
          <CardContent className="p-0">
            <div className="bg-gradient-to-br from-amber-500 to-orange-600 p-4 text-white">
              <Clock className="w-5 h-5 mb-1.5 opacity-80" />
              <p className="text-white/80 text-xs mb-0.5">آجل (دين)</p>
              <p className="text-lg font-bold" data-testid="sales-credit">{fmt(creditAmt)} <span className="text-xs">ر.ي</span></p>
            </div>
          </CardContent>
        </Card>
        <Card className="overflow-hidden border-0 shadow-md">
          <CardContent className="p-0">
            <div className="bg-gradient-to-br from-violet-500 to-purple-600 p-4 text-white">
              <Smartphone className="w-5 h-5 mb-1.5 opacity-80" />
              <p className="text-white/80 text-xs mb-0.5">محافظ إلكترونية</p>
              <p className="text-lg font-bold" data-testid="sales-wallets">{fmt(walletsAmt)} <span className="text-xs">ر.ي</span></p>
              <p className="text-white/60 text-[10px]">جيب • فلوسك • حاسب</p>
            </div>
          </CardContent>
        </Card>
        <Card className="overflow-hidden border-0 shadow-md">
          <CardContent className="p-0">
            <div className="bg-gradient-to-br from-indigo-500 to-indigo-700 p-4 text-white">
              <Building2 className="w-5 h-5 mb-1.5 opacity-80" />
              <p className="text-white/80 text-xs mb-0.5">تحويل بنكي</p>
              <p className="text-lg font-bold" data-testid="sales-banks">{fmt(banksAmt)} <span className="text-xs">ر.ي</span></p>
              <p className="text-white/60 text-[10px]">بنكي • تحويل</p>
            </div>
          </CardContent>
        </Card>
        <Card className="overflow-hidden border-0 shadow-md">
          <CardContent className="p-0">
            <div className="bg-gradient-to-br from-slate-600 to-slate-700 p-4 text-white">
              <BarChart3 className="w-5 h-5 mb-1.5 opacity-80" />
              <p className="text-white/80 text-xs mb-0.5">متوسط الفاتورة</p>
              <p className="text-lg font-bold" data-testid="sales-avg">{fmt(avgAmt)} <span className="text-xs">ر.ي</span></p>
              <p className="text-white/60 text-[10px]">{completed.length} فاتورة</p>
            </div>
          </CardContent>
        </Card>
      </div>

      {/* ─── Date filter ─── */}
      <Card>
        <CardContent className="p-4">
          <div className="flex items-center gap-2 mb-3">
            <Filter className="w-4 h-4 text-slate-500" />
            <span className="text-sm font-semibold text-slate-700">تصفية بالتاريخ</span>
          </div>
          <div className="grid grid-cols-1 md:grid-cols-4 gap-3 items-end">
            <div>
              <Label className="text-xs">من تاريخ</Label>
              <Input type="date" value={dateFrom} onChange={(e) => setDateFrom(e.target.value)} />
            </div>
            <div>
              <Label className="text-xs">إلى تاريخ</Label>
              <Input type="date" value={dateTo} onChange={(e) => setDateTo(e.target.value)} />
            </div>
            <button onClick={() => load()} className="bg-amber-500 hover:bg-amber-600 text-white h-10 rounded-md font-medium transition-colors">
              عرض النتائج
            </button>
            <div className="flex gap-2">
              <button onClick={() => setPreset(today, today)}
                className="flex-1 text-xs px-3 py-2 rounded-lg border border-slate-200 hover:bg-amber-50 hover:border-amber-300 transition-colors">
                اليوم
              </button>
              <button onClick={() => setPreset(firstMonth, today)}
                className="flex-1 text-xs px-3 py-2 rounded-lg border border-slate-200 hover:bg-amber-50 hover:border-amber-300 transition-colors">
                هذا الشهر
              </button>
            </div>
          </div>
        </CardContent>
      </Card>

      {/* ─── Daily Summary ─── */}
      <div>
        <h2 className="text-lg font-bold text-slate-900 mb-3 flex items-center gap-2">
          <TrendingUp className="w-5 h-5 text-emerald-500" />
          ملخص المبيعات اليومية
          {dateFrom === dateTo
            ? ` — يوم ${dateFrom}`
            : ` — من ${dateFrom} إلى ${dateTo}`}
        </h2>

        {loading ? (
          <div className="text-center py-10 text-slate-400">جاري التحميل...</div>
        ) : byDay.length === 0 ? (
          <div className="text-center py-10 bg-slate-50 rounded-xl border-2 border-dashed border-slate-200">
            <Receipt className="w-10 h-10 mx-auto text-slate-300 mb-2" />
            <p className="text-slate-400">لا توجد مبيعات في هذه الفترة</p>
          </div>
        ) : (
          <div className="space-y-3">
            {byDay.map((day) => {
              const isOpen = expandedDay === day.date;
              return (
                <Card key={day.date} className="overflow-hidden shadow-sm hover:shadow-md transition-shadow">
                  {/* Day header */}
                  <button className="w-full" onClick={() => setExpandedDay(isOpen ? null : day.date)}>
                    <div className="flex items-center justify-between px-5 py-4 bg-gradient-to-l from-emerald-50 to-transparent hover:from-emerald-100 transition-colors">
                      <div className="flex items-center gap-3">
                        <div className="w-10 h-10 rounded-xl bg-emerald-100 flex items-center justify-center flex-shrink-0">
                          <Calendar className="w-5 h-5 text-emerald-600" />
                        </div>
                        <div className="text-right">
                          <p className="font-bold text-slate-900 text-base">
                            {new Date(day.date + 'T00:00:00').toLocaleDateString('ar-EG', {
                              weekday: 'long', year: 'numeric', month: 'long', day: 'numeric',
                            })}
                          </p>
                          <p className="text-xs text-slate-500">{day.count} فاتورة</p>
                        </div>
                      </div>
                      <div className="flex items-center gap-6">
                        {/* payment method breakdown */}
                        <div className="hidden md:flex gap-3 text-xs">
                          {day.cash > 0 && (
                            <div className="text-right">
                              <p className="text-[10px] text-slate-400">نقدي</p>
                              <p className="font-bold text-blue-600">{fmt(day.cash)} ر.ي</p>
                            </div>
                          )}
                          {day.credit > 0 && (
                            <div className="text-right">
                              <p className="text-[10px] text-slate-400">آجل</p>
                              <p className="font-bold text-amber-600">{fmt(day.credit)} ر.ي</p>
                            </div>
                          )}
                          {day.wallets > 0 && (
                            <div className="text-right">
                              <p className="text-[10px] text-slate-400">محافظ</p>
                              <p className="font-bold text-violet-600">{fmt(day.wallets)} ر.ي</p>
                            </div>
                          )}
                          {day.banks > 0 && (
                            <div className="text-right">
                              <p className="text-[10px] text-slate-400">بنكي</p>
                              <p className="font-bold text-indigo-600">{fmt(day.banks)} ر.ي</p>
                            </div>
                          )}
                        </div>
                        <div className="text-left flex-shrink-0">
                          <p className="text-[10px] text-slate-400">إجمالي اليوم</p>
                          <p className="text-xl font-extrabold text-emerald-700">{fmt(day.total)} ر.ي</p>
                        </div>
                        {isOpen
                          ? <ChevronUp className="w-5 h-5 text-slate-400" />
                          : <ChevronDown className="w-5 h-5 text-slate-400" />}
                      </div>
                    </div>
                  </button>

                  {/* Expanded invoices */}
                  {isOpen && (
                    <div className="border-t">
                      <table className="w-full text-sm">
                        <thead className="bg-slate-50 text-slate-600">
                          <tr>
                            <th className="px-4 py-2 text-right font-medium">رقم الفاتورة</th>
                            <th className="px-4 py-2 text-right font-medium">الوقت</th>
                            <th className="px-4 py-2 text-center font-medium">الأصناف</th>
                            <th className="px-4 py-2 text-right font-medium">طريقة الدفع</th>
                            <th className="px-4 py-2 text-right font-medium">الحالة</th>
                            <th className="px-4 py-2 text-left font-medium">الإجمالي</th>
                          </tr>
                        </thead>
                        <tbody>
                          {day.rows.map((s) => {
                            const st = STATUS_LABEL[s.status] || STATUS_LABEL.completed;
                            return (
                              <tr key={s.id} className="border-t hover:bg-emerald-50/30 transition-colors"
                                  data-testid={`sale-row-${s.invoice_no}`}>
                                <td className="px-4 py-2.5 font-mono font-bold text-amber-700 text-xs">{s.invoice_no}</td>
                                <td className="px-4 py-2.5 text-slate-500 text-xs">
                                  {new Date(s.created_at).toLocaleTimeString('ar-EG', { hour: '2-digit', minute: '2-digit' })}
                                </td>
                                <td className="px-4 py-2.5 text-center text-slate-600">{s.items?.length || 0}</td>
                                <td className="px-4 py-2.5 text-slate-600 text-xs">
                                  {PAYMENT_LABELS[s.payment_method] || s.payment_method}
                                </td>
                                <td className="px-4 py-2.5">
                                  <Badge variant="outline" className={`text-xs ${st.cls}`}>{st.label}</Badge>
                                </td>
                                <td className="px-4 py-2.5 font-bold text-emerald-600 text-left">
                                  {fmt(s.total)} ر.ي
                                </td>
                              </tr>
                            );
                          })}
                        </tbody>
                        <tfoot>
                          <tr className="border-t-2 bg-emerald-50">
                            <td colSpan={3} className="px-4 py-2.5 text-xs text-slate-500">
                              نقدي: {fmt(day.cash)} | آجل: {fmt(day.credit)}
                              {day.wallets > 0 && ` | محافظ: ${fmt(day.wallets)}`}
                              {day.banks > 0 && ` | بنكي: ${fmt(day.banks)}`}
                            </td>
                            <td colSpan={2} className="px-4 py-2.5 font-bold text-slate-800">
                              إجمالي {day.date}
                            </td>
                            <td className="px-4 py-2.5 font-extrabold text-emerald-700 text-left text-base">
                              {fmt(day.total)} ر.ي
                            </td>
                          </tr>
                        </tfoot>
                      </table>
                    </div>
                  )}
                </Card>
              );
            })}

            {/* Grand total */}
            {byDay.length > 1 && (
              <div className="bg-gradient-to-l from-slate-800 to-slate-900 text-white rounded-xl px-5 py-4 shadow-lg">
                <div className="flex flex-wrap justify-between items-center gap-4">
                  <div>
                    <p className="font-bold text-lg">الإجمالي الكلي للفترة</p>
                    <p className="text-slate-400 text-sm">{byDay.length} يوم — {completed.length} فاتورة</p>
                  </div>
                  <div className="flex flex-wrap gap-6 text-left">
                    <div>
                      <p className="text-[10px] text-slate-400">إجمالي المبيعات</p>
                      <p className="text-xl font-extrabold text-emerald-400">{fmt(totalAmt)} ر.ي</p>
                    </div>
                    {returnsAmt > 0 && (
                      <div>
                        <p className="text-[10px] text-slate-400">إجمالي المرتجعات</p>
                        <p className="text-xl font-extrabold text-rose-400">- {fmt(returnsAmt)} ر.ي</p>
                      </div>
                    )}
                    <div>
                      <p className="text-[10px] text-slate-400">صافي المبيعات</p>
                      <p className="text-2xl font-extrabold text-green-400">{fmt(netAmt)} ر.ي</p>
                    </div>
                  </div>
                </div>
                <div className="mt-3 pt-3 border-t border-slate-700 flex flex-wrap gap-4 text-xs text-slate-400">
                  <span>نقدي: <span className="text-blue-400 font-bold">{fmt(cashAmt)}</span></span>
                  <span>آجل: <span className="text-amber-400 font-bold">{fmt(creditAmt)}</span></span>
                  {walletsAmt > 0 && <span>محافظ: <span className="text-violet-400 font-bold">{fmt(walletsAmt)}</span></span>}
                  {banksAmt > 0 && <span>بنكي: <span className="text-indigo-400 font-bold">{fmt(banksAmt)}</span></span>}
                  <span>متوسط الفاتورة: <span className="text-slate-300 font-bold">{fmt(avgAmt)} ر.ي</span></span>
                </div>
              </div>
            )}
          </div>
        )}
      </div>
    </div>
  );
};

export default Sales;
