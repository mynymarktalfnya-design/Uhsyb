import React, { useEffect, useState } from 'react';
import { Banknote, CheckCircle, Clock, Lock, RefreshCw, Wallet } from 'lucide-react';
import { Card, CardContent } from '../components/ui/card';
import { Button } from '../components/ui/button';
import { Input } from '../components/ui/input';
import { Label } from '../components/ui/label';
import { Textarea } from '../components/ui/textarea';
import api, { formatApiError } from '../lib/api';
import { toast } from '../hooks/use-toast';

const money = (n) => new Intl.NumberFormat('ar-EG', { maximumFractionDigits: 2 }).format(Number(n || 0));
const wallets = [['jaib', 'جيب'], ['fluusak', 'فلوسك'], ['hasib', 'حاسب']];

export default function CashierClose() {
  const [shift, setShift] = useState(null);
  const [loading, setLoading] = useState(true);
  const [actual, setActual] = useState('');
  const [notes, setNotes] = useState('');
  const [saving, setSaving] = useState(false);

  const load = async () => {
    setLoading(true);
    try { setShift((await api.get('/shifts/current')).data); }
    catch (e) { toast({ title: 'خطأ', description: formatApiError(e), variant: 'destructive' }); }
    finally { setLoading(false); }
  };
  useEffect(() => { load(); }, []);

  const close = async () => {
    if (!shift || actual === '' || Number(actual) < 0) {
      toast({ title: 'أدخل الرصيد الفعلي الموجود', variant: 'destructive' }); return;
    }
    setSaving(true);
    try {
      const result = (await api.post(`/shifts/${shift.id}/close`, { closing_cash: Number(actual), notes: notes || null })).data;
      setShift(result);
      toast({ title: '✅ تم إغلاق الوردية بنجاح' });
    } catch (e) { toast({ title: 'تعذر إغلاق الوردية', description: formatApiError(e), variant: 'destructive' }); }
    finally { setSaving(false); }
  };

  if (loading) return <div className="p-8 text-center"><RefreshCw className="mx-auto animate-spin" /></div>;
  if (!shift) return <div className="p-8" dir="rtl"><Card><CardContent className="p-8 text-center text-slate-500">لا توجد وردية مفتوحة حالياً. افتح وردية من نقطة البيع أولاً.</CardContent></Card></div>;

  const closed = shift.status !== 'open';
  const variance = actual === '' ? shift.variance : Number(actual) - Number(shift.expected_cash || 0);
  return <div className="p-6 space-y-6" dir="rtl" data-testid="cashier-close-page">
    <div className="flex items-center justify-between">
      <div><h1 className="text-3xl font-bold text-slate-900 flex items-center gap-2"><Lock className="text-purple-600" /> إغلاق الوردية</h1>
        <p className="text-sm text-slate-500 mt-1">{shift.cashier_name || 'الكاشير'} — بدأت في {new Date(shift.opened_at).toLocaleString('ar-EG')}</p></div>
      <div className="text-sm text-slate-500 flex gap-1 items-center"><Clock className="w-4 h-4" /> وقت العرض: {new Date().toLocaleString('ar-EG')}</div>
    </div>
    <div className="grid grid-cols-2 lg:grid-cols-4 gap-3">
      <Metric title="رصيد البداية" value={shift.opening_cash} />
      <Metric title="إجمالي المبيعات" value={shift.sales_total} />
      <Metric title="النقد" value={shift.cash_sales} />
      <Metric title="المصاريف النقدية" value={shift.cash_expenses} negative />
      <Metric title="المرتجعات" value={shift.total_returns} negative />
      <Metric title="النقد المتوقع" value={shift.expected_cash} highlight />
      <Metric title="الرصيد الفعلي" value={closed ? shift.closing_cash : actual} />
      <Metric title="الفرق" value={variance} highlight={Number(variance) === 0} />
    </div>
    <Card><CardContent className="p-5"><h2 className="font-bold text-slate-800 mb-4 flex items-center gap-2"><Wallet className="w-5 h-5" /> إجمالي المحافظ الإلكترونية</h2>
      <div className="grid grid-cols-1 md:grid-cols-3 gap-3">{wallets.map(([key, label]) => <div key={key} className="rounded-lg bg-slate-50 border p-4"><p className="text-sm text-slate-500">{label}</p><p className="text-xl font-bold text-slate-800">{money(shift.wallet_totals?.[key])} ر.ي</p></div>)}</div>
      <p className="text-xs text-slate-500 mt-3">تشمل المبيعات بالمحفظة بعد خصم المرتجعات المرتبطة بها.</p>
    </CardContent></Card>
    {!closed && <Card><CardContent className="p-5 space-y-4"><h2 className="font-bold flex items-center gap-2"><Banknote className="w-5 h-5" /> تثبيت الإغلاق</h2>
      <div><Label>الرصيد الفعلي الموجود <span className="text-rose-500">*</span></Label><Input type="number" min="0" step="0.01" value={actual} onChange={e => setActual(e.target.value)} className="text-xl font-bold text-center" data-testid="shift-closing-cash" /></div>
      {actual !== '' && <div className={`p-3 rounded-lg border-2 ${Number(variance) === 0 ? 'bg-emerald-50 border-emerald-300' : 'bg-amber-50 border-amber-300'}`}><span>الفرق بين المتوقع والفعلي: </span><strong>{Number(variance) > 0 ? '+' : ''}{money(variance)} ر.ي</strong></div>}
      <div><Label>ملاحظات</Label><Textarea value={notes} onChange={e => setNotes(e.target.value)} rows={2} /></div>
      <Button onClick={close} disabled={saving} className="w-full bg-purple-600 hover:bg-purple-700 text-white h-12" data-testid="confirm-shift-close">{saving ? 'جارٍ الإغلاق...' : 'تأكيد إغلاق الوردية'}</Button>
    </CardContent></Card>}
    {closed && <Card className="border-emerald-300 bg-emerald-50"><CardContent className="p-5 flex items-center gap-3 text-emerald-800"><CheckCircle className="w-6 h-6" /><div><strong>تم إغلاق الوردية.</strong><p className="text-sm">وقت الإغلاق: {new Date(shift.closed_at).toLocaleString('ar-EG')}</p></div></CardContent></Card>}
  </div>;
}

function Metric({ title, value, negative, highlight }) { return <Card className={highlight ? 'border-purple-300 bg-purple-50' : ''}><CardContent className="p-4"><p className="text-xs text-slate-500">{title}</p><p className={`text-xl font-bold mt-1 ${negative ? 'text-rose-700' : highlight ? 'text-purple-700' : 'text-slate-800'}`}>{money(value)} ر.ي</p></CardContent></Card>; }
