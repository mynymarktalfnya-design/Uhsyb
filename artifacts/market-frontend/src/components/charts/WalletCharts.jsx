import React from 'react';
import {
  PieChart, Pie, Cell, Tooltip, Legend, ResponsiveContainer,
  BarChart, Bar, XAxis, YAxis, CartesianGrid,
} from 'recharts';

export default function WalletCharts({ type, pieData, stats, colors, fmt, methodMeta }) {
  if (type === 'pie') {
    return (
      <ResponsiveContainer width="100%" height={240}>
        <PieChart>
          <Pie data={pieData} dataKey="value" nameKey="name" cx="50%" cy="50%"
            outerRadius={85} innerRadius={40} paddingAngle={3}
            label={({ name, pct }) => `${name} ${pct}%`}
            labelLine={false}>
            {pieData.map((_, i) => (
              <Cell key={i} fill={colors[i % colors.length]} />
            ))}
          </Pie>
          <Tooltip formatter={(v) => `${fmt(v)} ر.ي`} />
          <Legend wrapperStyle={{ fontSize: 11 }} />
        </PieChart>
      </ResponsiveContainer>
    );
  }

  return (
    <ResponsiveContainer width="100%" height={240}>
      <BarChart
        data={(stats?.items || []).map((it) => ({
          name: methodMeta(it.method).label,
          total: it.net_total,
          count: it.count,
        }))}
        margin={{ top: 5, right: 10, left: 0, bottom: 20 }}
      >
        <CartesianGrid strokeDasharray="3 3" stroke="#f1f5f9" />
        <XAxis dataKey="name" tick={{ fontSize: 10 }} angle={-15} textAnchor="end" />
        <YAxis tick={{ fontSize: 11 }} tickFormatter={(v) => `${(v / 1000).toFixed(0)}K`} />
        <Tooltip formatter={(v) => `${fmt(v)} ر.ي`} />
        <Bar dataKey="total" name="الصافي الحقيقي" radius={[6, 6, 0, 0]}>
          {(stats?.items || []).map((it, i) => (
            <Cell key={i} fill={methodMeta(it.method).color} />
          ))}
        </Bar>
      </BarChart>
    </ResponsiveContainer>
  );
}
