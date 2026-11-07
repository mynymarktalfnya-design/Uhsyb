import React, { useEffect, useState } from 'react';
import { CheckCircle2, FileText, RefreshCw, Search, Send, XCircle } from 'lucide-react';
import { Card, CardContent } from '../components/ui/card';
import { Button } from '../components/ui/button';
import { Input } from '../components/ui/input';
import { Label } from '../components/ui/label';
import { Badge } from '../components/ui/badge';
import api from '../lib/api';
import { toast } from '../hooks/use-toast';

const kindLabels = { sales: 'مبيعات', purchases: 'مشتريات', expenses: 'مصروفات', inventory: 'جرد المخزون', profit: 'ملخص الأرباح' };
const formatLabels = { text: 'رسالة نصية', pdf: 'PDF' };

export default function TelegramReportLogs() {
  const [filters, setFilters] = useState({ status: 'all', kind: 'all', date_from: '', date_to: '' });
  const [data, setData] = useState({ total: 0, items: [] });
  const [loading, setLoading] = useState(false);
  const [offset, setOffset] = useState(0);
  const limit = 50;

  const load = async (nextOffset = offset) => {
    setLoading(true);
    try {
      const params = { limit, offset: nextOffset };
      if (filters.status !== 'all') params.status = filters.status;
      if (filters.kind !== 'all') params.kind = filters.kind;
      if (filters.date_from) params.date_from = filters.date_from;
      if (filters.date_to) params.date_to = filters.date_to;
      const { data: result } = await api.get('/telegram/report-logs', { params });
      setData(result); setOffset(nextOffset);
    } catch (e) {
      toast({ title: 'تعذر تحميل سجل Telegram', description: e?.response?.data?.detail || 'تحقق من صلاحية المدير والاتصال بالخادم', variant: 'destructive' });
    } finally { setLoading(false); }
  };

  useEffect(() => { load(0); /* eslint-disable-next-line */ }, []);
  const totalPages = Math.max(1, Math.ceil(data.total / limit));
  const currentPage = Math.floor(offset / limit) + 1;
  const successful = data.items.filter((row) => row.status === 'success').length;
  const failed = data.items.filter((row) => row.status === 'failed').length;

  return (
    <div className="p-6 space-y-6" dir="rtl" data-testid="telegram-report-logs-page">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-3xl font-bold text-slate-900 flex items-center gap-2"><Send className="text-sky-500" /> سجل تقارير Telegram</h1>
          <p className="text-sm text-slate-500 mt-1">متابعة تفصيلية لنجاح أو فشل إرسال التقارير — للمدير فقط.</p>
        </div>
        <div className="flex gap-2"><Badge className="bg-emerald-100 text-emerald-700">نجاح الصفحة: {successful}</Badge><Badge className="bg-rose-100 text-rose-700">فشل الصفحة: {failed}</Badge><Button variant="outline" onClick={() => load(0)}><RefreshCw className="w-4 h-4 ml-1" /> تحديث</Button></div>
      </div>

      <Card><CardContent className="p-4"><div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-5 gap-3 items-end">
        <div><Label className="text-xs">الحالة</Label><select value={filters.status} onChange={(e) => setFilters({ ...filters, status: e.target.value })} className="h-10 w-full rounded-md border bg-white px-3 text-sm"><option value="all">كل الحالات</option><option value="success">ناجح</option><option value="failed">فاشل</option></select></div>
        <div><Label className="text-xs">نوع التقرير</Label><select value={filters.kind} onChange={(e) => setFilters({ ...filters, kind: e.target.value })} className="h-10 w-full rounded-md border bg-white px-3 text-sm"><option value="all">كل التقارير</option><option value="sales">المبيعات</option><option value="purchases">المشتريات</option><option value="expenses">المصروفات</option><option value="inventory">جرد المخزون</option><option value="profit">الأرباح</option></select></div>
        <div><Label className="text-xs">من تاريخ</Label><Input type="date" value={filters.date_from} onChange={(e) => setFilters({ ...filters, date_from: e.target.value })} /></div>
        <div><Label className="text-xs">إلى تاريخ</Label><Input type="date" value={filters.date_to} onChange={(e) => setFilters({ ...filters, date_to: e.target.value })} /></div>
        <div className="flex gap-2"><Button onClick={() => load(0)} className="bg-sky-600 hover:bg-sky-700 text-white"><Search className="w-4 h-4 ml-1" /> بحث</Button><Button variant="outline" onClick={() => { const empty = { status: 'all', kind: 'all', date_from: '', date_to: '' }; setFilters(empty); setTimeout(() => load(0), 0); }}>مسح</Button></div>
      </div></CardContent></Card>

      <Card><CardContent className="p-0 overflow-x-auto"><table className="w-full text-sm"><thead className="bg-slate-50 text-slate-700"><tr><th className="px-3 py-3 text-right">التاريخ والوقت</th><th className="px-3 py-3 text-right">التقرير</th><th className="px-3 py-3 text-right">الفترة</th><th className="px-3 py-3 text-right">الصيغة</th><th className="px-3 py-3 text-right">الحالة</th><th className="px-3 py-3 text-right">الملف / الخطأ</th><th className="px-3 py-3 text-right">المحادثة</th></tr></thead><tbody>
        {loading && <tr><td colSpan="7" className="text-center py-8 text-slate-400">جارٍ التحميل...</td></tr>}
        {!loading && !data.items.length && <tr><td colSpan="7" className="text-center py-8 text-slate-400">لا توجد محاولات إرسال ضمن الفلتر المحدد.</td></tr>}
        {!loading && data.items.map((row) => <tr key={row.id} className={`border-t align-top ${row.status === 'failed' ? 'bg-rose-50' : ''}`}><td className="px-3 py-3 text-xs font-mono whitespace-nowrap">{row.created_at ? new Date(row.created_at).toLocaleString('ar-EG') : '—'}</td><td className="px-3 py-3 font-medium">{kindLabels[row.kind] || row.kind}</td><td className="px-3 py-3">{row.period || '—'}</td><td className="px-3 py-3"><Badge variant="outline"><FileText className="w-3 h-3 ml-1" />{formatLabels[row.format] || row.format}</Badge></td><td className="px-3 py-3">{row.status === 'success' ? <Badge className="bg-emerald-100 text-emerald-700"><CheckCircle2 className="w-3 h-3 ml-1" /> ناجح</Badge> : <Badge className="bg-rose-100 text-rose-700"><XCircle className="w-3 h-3 ml-1" /> فاشل</Badge>}</td><td className="px-3 py-3 max-w-[280px] break-words text-xs text-slate-600">{row.status === 'failed' ? row.error || 'خطأ غير محدد' : row.filename || 'تم الإرسال كنص'}</td><td className="px-3 py-3 font-mono text-xs">{row.chat_id || '—'}</td></tr>)}
      </tbody></table></CardContent></Card>
      <div className="flex items-center justify-between"><p className="text-sm text-slate-500">الإجمالي: <strong>{data.total}</strong> | صفحة <strong>{currentPage}</strong> من <strong>{totalPages}</strong></p><div className="flex gap-2"><Button variant="outline" disabled={offset <= 0 || loading} onClick={() => load(Math.max(0, offset - limit))}>السابق</Button><Button variant="outline" disabled={currentPage >= totalPages || loading} onClick={() => load(offset + limit)}>التالي</Button></div></div>
    </div>
  );
}
