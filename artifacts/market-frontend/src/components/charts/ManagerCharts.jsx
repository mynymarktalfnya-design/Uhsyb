import React from 'react';
import {
  AreaChart, Area, BarChart, Bar, PieChart, Pie, Cell,
  XAxis, YAxis, CartesianGrid, Tooltip, ResponsiveContainer, Legend,
} from 'recharts';

const PIE_COLORS = ['#f59e0b', '#10b981', '#3b82f6', '#8b5cf6', '#ec4899', '#06b6d4', '#ef4444'];

export default function ManagerCharts({ variant, data, formatMoney }) {
  if (variant === 'expenses') {
    if (!data?.expenses?.categories?.length) return null;
    return (
      <ResponsiveContainer width="100%" height={140}>
        <PieChart>
          <Pie data={data.expenses.categories} dataKey="total" nameKey="category" cx="50%" cy="50%"
               outerRadius={55} innerRadius={28} paddingAngle={2}>
            {data.expenses.categories.map((_, i) => (
              <Cell key={i} fill={PIE_COLORS[i % PIE_COLORS.length]} />
            ))}
          </Pie>
          <Tooltip formatter={(v) => formatMoney(v)} />
          <Legend wrapperStyle={{ fontSize: 11 }} />
        </PieChart>
      </ResponsiveContainer>
    );
  }

  if (variant === 'financial') {
    return (
      <ResponsiveContainer width="100%" height={280}>
        <AreaChart data={data?.chart_30d || []} margin={{ top: 10, right: 20, left: 0, bottom: 0 }}>
          <defs>
            <linearGradient id="gSales" x1="0" y1="0" x2="0" y2="1">
              <stop offset="5%" stopColor="#10b981" stopOpacity={0.8} />
              <stop offset="95%" stopColor="#10b981" stopOpacity={0} />
            </linearGradient>
            <linearGradient id="gExp" x1="0" y1="0" x2="0" y2="1">
              <stop offset="5%" stopColor="#ef4444" stopOpacity={0.8} />
              <stop offset="95%" stopColor="#ef4444" stopOpacity={0} />
            </linearGradient>
            <linearGradient id="gProfit" x1="0" y1="0" x2="0" y2="1">
              <stop offset="5%" stopColor="#f59e0b" stopOpacity={0.8} />
              <stop offset="95%" stopColor="#f59e0b" stopOpacity={0} />
            </linearGradient>
          </defs>
          <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
          <XAxis dataKey="date" tick={{ fontSize: 10 }} tickFormatter={(d) => d.slice(5)} />
          <YAxis tick={{ fontSize: 11 }} />
          <Tooltip formatter={(v) => formatMoney(v)} labelFormatter={(d) => new Date(d).toLocaleDateString('ar-EG')} />
          <Legend wrapperStyle={{ fontSize: 12 }} />
          <Area type="monotone" dataKey="sales" name="إجمالي المبيعات" stroke="#10b981" fill="url(#gSales)" />
          <Area type="monotone" dataKey="returns" name="المرتجعات" stroke="#ef4444" fill="none" strokeDasharray="5 3" />
          <Area type="monotone" dataKey="net_sales" name="صافي المبيعات" stroke="#22c55e" fill="url(#gProfit)" strokeWidth={2} />
          <Area type="monotone" dataKey="expenses" name="المصروفات" stroke="#f43f5e" fill="url(#gExp)" />
        </AreaChart>
      </ResponsiveContainer>
    );
  }

  if (variant === 'payments') {
    const labels = {
      cash: 'نقداً', jaib: 'جيب', fluusak: 'فلوسك', hasib: 'حاسب',
      banki: 'بنكي', bank_transfer: 'تحويل', credit: 'آجل',
    };
    return (
      <ResponsiveContainer width="100%" height={250}>
        <BarChart data={(data?.payment_methods || []).map((p) => ({ ...p, label: labels[p.method] || p.method }))}
                  margin={{ top: 5, right: 10, left: 0, bottom: 5 }}>
          <CartesianGrid strokeDasharray="3 3" />
          <XAxis dataKey="label" tick={{ fontSize: 11 }} />
          <YAxis tick={{ fontSize: 11 }} />
          <Tooltip formatter={(v) => formatMoney(v)} />
          <Bar dataKey="total" fill="#3b82f6" radius={[6, 6, 0, 0]} />
        </BarChart>
      </ResponsiveContainer>
    );
  }

  return null;
}
