/**
 * Professional PDF Export — Mini Market Management System
 *
 * Features:
 *  - Full Arabic RTL via html2canvas → jsPDF (perfect Arabic, no font hacks)
 *  - Auto page numbering for multi-page PDFs
 *  - PAID / OUTSTANDING / PARTIAL stamps on invoices and statements
 *  - Pre-print validation (totals, balances, return totals, exchange diff)
 *  - A4 (sales/purchase invoices, statements, reports)
 *  - 58mm and 80mm THERMAL receipt support
 *  - Brand header (logo + store name) + footer with generation timestamp
 *  - QR codes for verification
 */
import { STORE } from '../config/store';
import { formatPurchaseQuantity } from './statementUtils';
import { toast } from '../hooks/use-toast';

let pdfDependenciesPromise;
let qrCodePromise;

function loadPdfDependencies() {
  pdfDependenciesPromise ??= Promise.all([
    import('jspdf'),
    import('html2canvas'),
  ]).then(([jspdf, html2canvas]) => ({
    jsPDF: jspdf.default,
    html2canvas: html2canvas.default,
  }));
  return pdfDependenciesPromise;
}

function loadQRCode() {
  qrCodePromise ??= import('qrcode').then((module) => module.default);
  return qrCodePromise;
}

// ====================== BRAND ======================
const BRAND = {
  name:        STORE.name,
  address:     STORE.address,
  phone:       STORE.phone,
  tagline:     STORE.tagline,
  primary:     '#f59e0b',
  primaryDark: '#d97706',
  dark:        '#0f172a',
  green:       '#10b981',
  red:         '#dc2626',
  amber:       '#f59e0b',
  gray:        '#64748b',
};

// Self-contained vector mark: it keeps exported PDFs portable and print-safe.
const STORE_LOGO_DATA_URL = `data:image/svg+xml;charset=UTF-8,${encodeURIComponent(`
  <svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 96 96">
    <rect width="96" height="96" rx="22" fill="#f59e0b"/>
    <path d="M18 42h60L72 25H24z" fill="#0f172a"/>
    <path d="M21 43v32h54V43" fill="#fff"/>
    <path d="M18 43c2 7 10 7 13 0 3 7 11 7 14 0 3 7 11 7 14 0 3 7 11 7 14 0" fill="none" stroke="#f59e0b" stroke-width="5" stroke-linecap="round"/>
    <path d="M39 75V57h18v18" fill="#0f172a"/>
    <circle cx="48" cy="34" r="5" fill="#fbbf24"/>
  </svg>
`)}`;

// ====================== FORMATTERS ======================
const money = (n) =>
  new Intl.NumberFormat('en-US', { minimumFractionDigits: 0, maximumFractionDigits: 2 }).format(Number(n) || 0);

const fmtInt = (n) => new Intl.NumberFormat('en-US').format(Number(n) || 0);

const arabicDateTime = (d) => {
  if (!d) return '—';
  try {
    return new Date(d).toLocaleString('ar-EG', {
      year: 'numeric', month: '2-digit', day: '2-digit',
      hour: '2-digit', minute: '2-digit',
    });
  } catch { return '—'; }
};

const arabicDate = (d) => {
  if (!d) return '—';
  try {
    return new Date(d).toLocaleDateString('ar-EG', {
      year: 'numeric', month: '2-digit', day: '2-digit',
    });
  } catch { return '—'; }
};

async function qrDataUrl(text, size = 100) {
  try {
    const QRCode = await loadQRCode();
    return await QRCode.toDataURL(String(text || '—'), {
      width: size, margin: 1, errorCorrectionLevel: 'M',
      color: { dark: '#0f172a', light: '#ffffff' },
    });
  } catch { return null; }
}

// ====================== VALIDATION ======================
/**
 * Validates that line totals and grand total match.
 * @returns { ok: boolean, errors: string[] }
 */
export function validateInvoice({ items, total, paid, remaining }) {
  const errors = [];
  if (!Array.isArray(items) || items.length === 0) {
    errors.push('لا توجد أصناف في الفاتورة');
  } else {
    items.forEach((it, idx) => {
      const qty = Number(it.quantity);
      const price = Number(it.unit_price ?? it.unit_cost);
      const lineTotal = Number(it.total ?? (qty * price));
      if (!Number.isFinite(qty) || qty <= 0) errors.push(`صنف #${idx + 1}: كمية غير صحيحة`);
      if (!Number.isFinite(price) || price < 0) errors.push(`صنف #${idx + 1}: سعر غير صحيح`);
      if (Math.abs(lineTotal - qty * price) > 0.05) {
        errors.push(`صنف #${idx + 1}: إجمالي السطر لا يطابق (الكمية × السعر)`);
      }
    });
    const sumLines = items.reduce((s, it) =>
      s + Number(it.total ?? (Number(it.quantity) * Number(it.unit_price ?? it.unit_cost ?? 0))), 0);
    if (Math.abs(sumLines - Number(total || 0)) > 0.1) {
      errors.push(`الإجمالي (${money(total)}) لا يطابق مجموع الأصناف (${money(sumLines)})`);
    }
  }
  if (paid != null && remaining != null) {
    const expected = Number(total || 0) - Number(paid || 0);
    if (Math.abs(expected - Number(remaining)) > 0.1) {
      errors.push(`المتبقي (${money(remaining)}) لا يساوي الإجمالي - المدفوع (${money(expected)})`);
    }
  }
  return { ok: errors.length === 0, errors };
}

/**
 * Validates a statement (customer/supplier)
 */
export function validateStatement({ entries, opening, closing }) {
  const errors = [];
  if (!Array.isArray(entries)) {
    errors.push('قائمة الحركات غير صحيحة');
    return { ok: false, errors };
  }
  let running = Number(opening || 0);
  for (let i = 0; i < entries.length; i++) {
    const e = entries[i];
    running += Number(e.debit || 0) - Number(e.credit || 0);
    if (e.balance != null && Math.abs(Number(e.balance) - running) > 0.1) {
      errors.push(`رصيد متراكم خاطئ عند الحركة #${i + 1} (متوقع ${money(running)}, مسجّل ${money(e.balance)})`);
      break;
    }
  }
  if (closing != null && Math.abs(running - Number(closing)) > 0.1) {
    errors.push(`الرصيد الختامي (${money(closing)}) لا يطابق المحسوب (${money(running)})`);
  }
  return { ok: errors.length === 0, errors };
}

/**
 * Validates exchange diff = new_total - return_value
 */
export function validateExchange({ returnValue, newTotal, diff }) {
  const errors = [];
  const expected = Number(newTotal || 0) - Number(returnValue || 0);
  if (Math.abs(expected - Number(diff || 0)) > 0.1) {
    errors.push(`فرق الاستبدال (${money(diff)}) لا يطابق (الجديد - المرتجع) = ${money(expected)}`);
  }
  return { ok: errors.length === 0, errors };
}

// Determine payment status & stamp
function paymentStatus(total, paid) {
  const t = Number(total || 0);
  const p = Number(paid || 0);
  if (p >= t - 0.01) return { code: 'PAID', label: 'مسدد بالكامل', color: BRAND.green };
  if (p <= 0.01) return { code: 'OUTSTANDING', label: 'متبقي على الحساب', color: BRAND.red };
  return { code: 'PARTIAL', label: 'سداد جزئي', color: BRAND.amber };
}

// ====================== CORE RENDERER ======================
function mountOffscreen(html, widthMm = 210) {
  const wrapper = document.createElement('div');
  const widthPx = Math.round(widthMm * 3.78);  // 96 DPI
  Object.assign(wrapper.style, {
    position: 'fixed',
    left: '-99999px',
    top: '0',
    width: `${widthPx}px`,
    background: '#ffffff',
    direction: 'rtl',
    fontFamily: '"Tajawal","Cairo","Noto Sans Arabic",system-ui,Arial,sans-serif',
    fontSize: '13px',
    color: '#0f172a',
    zIndex: '-1000',
    boxSizing: 'border-box',
  });
  wrapper.innerHTML = html;
  document.body.appendChild(wrapper);
  return wrapper;
}

async function htmlToPdfDownload(el, filename, opts = {}) {
  const { jsPDF, html2canvas } = await loadPdfDependencies();
  const orientation = opts.orientation || 'p';
  const format = opts.format || 'a4';  // a4 | [width_mm, height_mm]

  const canvas = await html2canvas(el, {
    scale: 2,
    useCORS: true,
    backgroundColor: '#ffffff',
    windowWidth: el.scrollWidth,
    windowHeight: el.scrollHeight,
  });
  const imgData = canvas.toDataURL('image/png');
  const pdf = new jsPDF({ orientation, unit: 'mm', format, compress: true });

  const pageW = pdf.internal.pageSize.getWidth();
  const pageH = pdf.internal.pageSize.getHeight();
  const imgW = pageW;
  const imgH = (canvas.height * imgW) / canvas.width;

  let totalPages;
  if (imgH <= pageH) {
    pdf.addImage(imgData, 'PNG', 0, 0, imgW, imgH, undefined, 'FAST');
    totalPages = 1;
  } else {
    totalPages = Math.ceil(imgH / pageH);
    let offsetY = 0;
    for (let i = 0; i < totalPages; i++) {
      if (i > 0) pdf.addPage();
      pdf.addImage(imgData, 'PNG', 0, -offsetY, imgW, imgH, undefined, 'FAST');
      offsetY += pageH;
    }
  }

  // Add page numbers (multi-page only) — for A4
  if (totalPages > 1 && format === 'a4') {
    for (let i = 1; i <= totalPages; i++) {
      pdf.setPage(i);
      pdf.setFontSize(8);
      pdf.setTextColor(100);
      pdf.text(`صفحة ${i} من ${totalPages}`, pageW / 2, pageH - 5, { align: 'center' });
    }
  }

  pdf.save(filename);
}

// ====================== HTML BUILDING BLOCKS ======================
function brandHeaderHtml({ title, voucherNo, dateLabel }) {
  return `
    <div dir="rtl" style="background:linear-gradient(135deg,${BRAND.dark} 0%,${BRAND.dark} 58%,${BRAND.primaryDark} 100%);color:#fff;padding:16px 24px 18px;border-bottom:5px solid ${BRAND.primary};">
      <div style="display:flex;justify-content:space-between;align-items:center;gap:14px;">
        <div style="display:flex;gap:14px;align-items:center;">
          <img src="${STORE_LOGO_DATA_URL}" alt="شعار ${BRAND.name}" style="width:58px;height:58px;border-radius:15px;display:block;box-shadow:0 4px 14px rgba(245,158,11,.38);" />
          <div>
            <div style="font-size:20px;font-weight:900;letter-spacing:.3px;">${BRAND.name}</div>
            <div style="font-size:11px;opacity:.75;margin-top:2px;">${BRAND.tagline}</div>
            <div style="font-size:10px;opacity:.72;margin-top:4px;">${BRAND.address} • ${BRAND.phone}</div>
          </div>
        </div>
        <div style="text-align:left;min-width:155px;">
          <div style="font-size:18px;font-weight:800;color:#fcd34d;">${title}</div>
          ${voucherNo ? `<div style="font-family:monospace;font-size:13px;opacity:.9;margin-top:3px;">${voucherNo}</div>` : ''}
          ${dateLabel ? `<div style="font-size:11px;opacity:.85;margin-top:2px;">${dateLabel}</div>` : ''}
        </div>
      </div>
    </div>
  `;
}

function footerHtml() {
  return `
    <div style="text-align:center;padding:14px 18px 8px;margin-top:18px;border-top:2px dashed #cbd5e1;color:#64748b;font-size:10px;">
      <div style="font-weight:800;color:#0f172a;font-size:12px;">${BRAND.name}</div>
      <div style="font-weight:600;margin-top:2px;">${BRAND.address} • هاتف: ${BRAND.phone}</div>
      <div style="margin-top:4px;">${BRAND.tagline}</div>
      <div style="margin-top:3px;">طُبع في: <strong>${arabicDateTime(new Date())}</strong></div>
    </div>
  `;
}

/**
 * Diagonal stamp overlay (PAID / OUTSTANDING / PARTIAL)
 */
function stampHtml(status) {
  return `
    <div style="position:absolute;top:140px;left:50%;transform:translate(-50%,0) rotate(-12deg);
      border:4px solid ${status.color};color:${status.color};font-weight:900;font-size:36px;
      padding:10px 36px;border-radius:14px;opacity:.18;letter-spacing:2px;pointer-events:none;
      text-align:center;white-space:nowrap;background:rgba(255,255,255,.5);
      box-shadow:0 0 0 4px ${status.color}11;">
      ${status.label}
    </div>
  `;
}

function infoRow(label, value, opts = {}) {
  const color = opts.color || BRAND.dark;
  return `
    <div dir="rtl" style="display:flex;flex-direction:row;align-items:baseline;gap:12px;min-height:28px;padding:6px 0;border-bottom:1px dashed #e2e8f0;font-size:12.5px;direction:rtl;unicode-bidi:plaintext;text-align:right;">
      <span style="flex:0 0 38%;color:#64748b;text-align:right;white-space:nowrap;">${label}</span>
      <span style="flex:1;min-width:0;font-weight:700;color:${color};text-align:left;direction:rtl;unicode-bidi:plaintext;overflow-wrap:anywhere;">${value ?? '—'}</span>
    </div>
  `;
}

function totalsCard({ label, value, color = BRAND.primary }) {
  return `
    <div style="background:linear-gradient(135deg,${color} 0%,${BRAND.dark} 100%);color:#fff;padding:14px 20px;border-radius:12px;display:flex;justify-content:space-between;align-items:center;box-shadow:0 4px 12px rgba(15,23,42,.2);">
      <div style="font-size:13px;opacity:.9;">${label}</div>
      <div style="font-size:24px;font-weight:900;letter-spacing:.4px;">${value} <span style="font-size:13px;opacity:.85;">ر.ي</span></div>
    </div>
  `;
}

// ====================== ITEM TABLE ======================
function itemsTableHtml(items, accent) {
  if (!items || items.length === 0) return '';
  return `
    <div style="margin-top:14px;border-radius:10px;overflow:hidden;border:1px solid #cbd5e1;box-shadow:0 2px 5px rgba(15,23,42,.05);">
      <div style="padding:8px 12px;background:#f8fafc;color:${BRAND.dark};font-size:12px;font-weight:900;border-bottom:1px solid #e2e8f0;">تفاصيل الأصناف</div>
      <table dir="rtl" style="width:100%;border-collapse:collapse;font-size:12px;direction:rtl;">
        <thead>
          <tr style="background:${accent};color:#fff;">
            <th style="padding:8px;text-align:center;width:36px;">#</th>
            <th style="padding:8px;text-align:right;">الصنف</th>
            <th style="padding:8px;text-align:center;width:80px;">الكمية</th>
            <th style="padding:8px;text-align:center;width:90px;">سعر الوحدة</th>
            <th style="padding:8px;text-align:center;width:100px;">الإجمالي</th>
          </tr>
        </thead>
        <tbody>
          ${items.map((it, idx) => {
            const qty = Number(it.quantity || 0);
            const price = Number(it.unit_price ?? it.unit_cost ?? 0);
            const lineTotal = Number(it.total ?? it.refund_amount ?? (qty * price));
            const name = it.name || it.product_name || '—';
            const sku = it.sku || it.product_sku;
            const unitLabel = it.unit === 'carton' ? ' (كرتون)' : '';
            return `
              <tr style="background:${idx % 2 ? '#fffbeb' : '#ffffff'};border-top:1px solid #f1f5f9;page-break-inside:avoid;">
                <td style="padding:7px;text-align:center;font-weight:700;color:#94a3b8;">${idx + 1}</td>
                <td style="padding:7px;text-align:right;">
                  <div style="font-weight:700;color:#0f172a;">${name}${unitLabel}</div>
                  ${sku ? `<div style="font-size:10px;color:#94a3b8;font-family:monospace;">${sku}</div>` : ''}
                </td>
                <td style="padding:7px;text-align:center;font-weight:600;">${fmtInt(qty)}</td>
                <td style="padding:7px;text-align:center;">${money(price)}</td>
                <td style="padding:7px;text-align:center;font-weight:700;color:${accent};">${money(lineTotal)}</td>
              </tr>
            `;
          }).join('')}
        </tbody>
      </table>
    </div>
  `;
}

// ====================== UNIVERSAL VOUCHER PDF (A4) ======================
/**
 * Universal voucher / invoice PDF.
 * @param {Object} opts
 *   - title, voucherNo, dateISO
 *   - subjectLabel ('العميل','التاجر','الكاشير'), subjectName
 *   - originalInvoiceLabel, originalInvoiceNo (for return/exchange vouchers)
 *   - paymentMethod, employeeName, approverName, reason, notes
 *   - items: [{name, sku, quantity, unit_price, total, unit}]
 *   - total, paid, remaining (for sale/purchase invoices)
 *   - extraRows: [{label, value, highlight}]
 *   - accent ('#10b981' etc.)
 *   - showStamp (boolean) — auto if paid/remaining provided
 *   - skipValidation (boolean) — bypass validation
 */
export async function exportVoucherPDF(opts) {
  const accent = opts.accent || BRAND.primary;
  const items  = opts.items || [];
  const total  = Number(opts.total || 0);
  const paid   = opts.paid != null ? Number(opts.paid) : null;
  const remaining = opts.remaining != null ? Number(opts.remaining)
                  : (paid != null ? total - paid : null);

  // Validation
  if (!opts.skipValidation && items.length > 0) {
    const v = validateInvoice({ items, total, paid, remaining });
    if (!v.ok) {
      const msg = 'تعذّر إنشاء PDF — بيانات غير متطابقة:\n• ' + v.errors.join('\n• ');
      toast({ title: 'فشل التحقق', description: msg, variant: 'destructive' });
      throw new Error(msg);
    }
  }

  const qr = await qrDataUrl(`${opts.voucherNo}|${opts.dateISO}|${total}`);
  const status = (paid != null) ? paymentStatus(total, paid) : null;

  // Compose top info grid
  const infoCells = [];
  if (opts.subjectName) infoCells.push(infoRow(opts.subjectLabel || 'الطرف', opts.subjectName));
  if (opts.originalInvoiceNo) infoCells.push(infoRow(opts.originalInvoiceLabel || 'الفاتورة الأصلية',
    `<span style="font-family:monospace;color:${accent};">${opts.originalInvoiceNo}</span>`));
  if (opts.paymentMethod) infoCells.push(infoRow('طريقة الدفع', opts.paymentMethod));
  if (opts.employeeName) infoCells.push(infoRow('الموظف المنفّذ', opts.employeeName));
  if (opts.approverName) infoCells.push(infoRow('اعتمد', opts.approverName));
  if (opts.reason) infoCells.push(infoRow('السبب', opts.reason));
  infoCells.push(infoRow('التاريخ والوقت', arabicDateTime(opts.dateISO)));

  // Extra rows
  const extraRowsHtml = (opts.extraRows || []).map((r) => `
    <div style="display:flex;justify-content:space-between;padding:9px 14px;background:${
      r.highlight === 'red' ? '#fef2f2' : r.highlight === 'green' ? '#f0fdf4' : '#f8fafc'
    };border-radius:8px;margin-top:6px;border-right:4px solid ${
      r.highlight === 'red' ? BRAND.red : r.highlight === 'green' ? BRAND.green : BRAND.gray
    };">
      <span style="color:#475569;font-weight:600;">${r.label}</span>
      <span style="font-weight:800;color:${r.highlight === 'red' ? BRAND.red : r.highlight === 'green' ? BRAND.green : BRAND.dark};">${r.value}</span>
    </div>
  `).join('');

  // Payment summary cards (if paid given)
  const paymentSummaryHtml = (paid != null) ? `
    <div style="display:grid;grid-template-columns:1fr 1fr 1fr;gap:10px;margin:14px 24px 0;">
      <div style="background:#f8fafc;border:2px solid #e2e8f0;border-radius:10px;padding:10px 14px;text-align:center;">
        <div style="font-size:11px;color:#64748b;">الإجمالي</div>
        <div style="font-size:18px;font-weight:900;color:${BRAND.dark};">${money(total)} <span style="font-size:11px;">ر.ي</span></div>
      </div>
      <div style="background:#f0fdf4;border:2px solid #86efac;border-radius:10px;padding:10px 14px;text-align:center;">
        <div style="font-size:11px;color:#15803d;">المدفوع</div>
        <div style="font-size:18px;font-weight:900;color:${BRAND.green};">${money(paid)} <span style="font-size:11px;">ر.ي</span></div>
      </div>
      <div style="background:${remaining > 0.01 ? '#fef2f2' : '#f0fdf4'};border:2px solid ${remaining > 0.01 ? '#fca5a5' : '#86efac'};border-radius:10px;padding:10px 14px;text-align:center;">
        <div style="font-size:11px;color:${remaining > 0.01 ? '#b91c1c' : '#15803d'};">المتبقي</div>
        <div style="font-size:18px;font-weight:900;color:${remaining > 0.01 ? BRAND.red : BRAND.green};">${money(remaining || 0)} <span style="font-size:11px;">ر.ي</span></div>
      </div>
    </div>
  ` : '';

  const html = `
    <div style="position:relative;padding:0 0 18px;background:#fff;font-family:inherit;">
      ${brandHeaderHtml({ title: opts.title, voucherNo: opts.voucherNo, dateLabel: arabicDateTime(opts.dateISO) })}

      ${status ? stampHtml(status) : ''}

      <div style="padding:20px 24px;display:flex;gap:20px;">
        <div style="flex:1;">
          ${infoCells.join('')}
        </div>
        ${qr ? `
          <div style="text-align:center;align-self:flex-start;">
            <img src="${qr}" style="width:96px;height:96px;display:block;border:5px solid ${accent};border-radius:10px;" />
            <div style="font-size:9px;color:#94a3b8;margin-top:5px;">رمز التحقق</div>
          </div>
        ` : ''}
      </div>

      ${items.length > 0 ? `<div style="padding:0 24px;">${itemsTableHtml(items, accent)}</div>` : ''}

      ${extraRowsHtml ? `<div style="margin-top:14px;padding:0 24px;">${extraRowsHtml}</div>` : ''}

      <div style="margin:18px 24px 0;">
        ${totalsCard({ label: 'الإجمالي النهائي', value: money(total), color: accent })}
      </div>

      ${paymentSummaryHtml}

      ${opts.notes ? `
        <div style="margin:14px 24px 0;padding:12px 16px;background:#fffbeb;border-right:4px solid ${BRAND.amber};border-radius:8px;font-size:12px;color:#78350f;">
          <strong>ملاحظات:</strong> ${opts.notes}
        </div>
      ` : ''}

      <!-- Signatures -->
      <div style="display:flex;justify-content:space-around;margin-top:30px;padding:0 24px;gap:30px;">
        <div style="text-align:center;flex:1;">
          <div style="border-top:1.5px dashed #94a3b8;padding-top:6px;font-size:11px;color:#64748b;">توقيع الموظف</div>
        </div>
        <div style="text-align:center;flex:1;">
          <div style="border-top:1.5px dashed #94a3b8;padding-top:6px;font-size:11px;color:#64748b;">توقيع المستلم</div>
        </div>
      </div>

      ${footerHtml()}
    </div>
  `;

  const el = mountOffscreen(html, 210);
  try {
    await htmlToPdfDownload(el, `${opts.voucherNo || 'voucher'}.pdf`, { orientation: 'p', format: 'a4' });
  } finally {
    document.body.removeChild(el);
  }
}

// ====================== STATEMENT PDF (A4 landscape) ======================
/**
 * Account statement (customer / supplier)
 * @param {Object} opts
 *   - title ('كشف حساب عميل' / 'كشف حساب تاجر')
 *   - name, phone, dateFrom, dateTo
 *   - opening, closing, balance
 *   - entries: [{date, op_no, type, description, debit, credit, balance, items}]
 *   - kind: 'customer' | 'supplier' (affects stamp logic)
 *   - totalInvoices, totalPaid, totalReturns (summary cards)
 */
export async function exportStatementPDF(opts) {
  const entries = opts.entries || [];
  const closing = opts.closing ?? opts.balance ?? 0;
  const opening = opts.opening ?? 0;

  // Validation
  if (!opts.skipValidation) {
    const v = validateStatement({ entries, opening, closing });
    if (!v.ok) {
      const msg = 'تعذّر إنشاء PDF — الكشف يحتوي تناقضات:\n• ' + v.errors.join('\n• ');
      toast({ title: 'فشل التحقق', description: msg, variant: 'destructive' });
      throw new Error(msg);
    }
  }

  const qr = await qrDataUrl(`STMT|${opts.name}|${closing}`);

  // Stamp: if closing balance ~ 0, "مسدد بالكامل" — else "متبقي على الحساب"
  const status = Math.abs(Number(closing)) < 0.01
    ? { code: 'PAID', label: 'مسدد بالكامل', color: BRAND.green }
    : { code: 'OUTSTANDING', label: 'متبقي على الحساب', color: BRAND.red };

  const paymentLabels = {
    cash: 'نقداً', jaib: 'جيب', fluusak: 'فلوسك', hasib: 'حاسب',
    banki: 'بنكي', bank_transfer: 'تحويل بنكي', credit: 'آجل',
  };
  const rowsHtml = entries.map((e, idx) => {
    const method = e.payment_method ? ` — ${paymentLabels[e.payment_method] || e.payment_method}` : '';
    const extra = [
      e.type === 'purchase' && e.remaining > 0 ? `متبقي الفاتورة: ${money(e.remaining)} ر.ي` : '',
      e.type === 'return' && e.purchase_ref ? `عن فاتورة: ${e.purchase_ref}` : '',
      e.supplier_invoice_no ? `رقم فاتورة التاجر: ${e.supplier_invoice_no}` : '',
      e.reason ? `السبب: ${e.reason}` : '',
      e.notes ? `ملاحظة: ${e.notes}` : '',
    ].filter(Boolean).join(' · ');
    const itemRows = (e.items || []).map((it, itemIdx) => {
       const quantity = formatPurchaseQuantity(it);
       const price = it.carton_cost != null
         ? `${money(it.carton_cost)} ر.ي/كرتون`
         : `${money(it.unit_cost ?? it.unit_price)} ر.ي`;
      return `
        <tr>
          <td style="padding:4px 6px;color:#94a3b8;width:24px;">${itemIdx + 1}</td>
          <td style="padding:4px 6px;font-weight:600;">${it.product_name || '—'}</td>
          <td style="padding:4px 6px;text-align:center;">${quantity}</td>
          <td style="padding:4px 6px;text-align:center;">${price}</td>
          <td style="padding:4px 6px;text-align:center;font-weight:700;">${money(it.total)} ر.ي</td>
        </tr>`;
    }).join('');
    const detailsRow = itemRows ? `
      <tr style="background:#f8fafc;">
         <td colspan="8" style="padding:5px 12px 7px;">
          <div style="font-size:10px;color:#64748b;font-weight:700;margin-bottom:3px;">تفاصيل الأصناف</div>
          <table dir="rtl" style="width:100%;border-collapse:collapse;font-size:10.5px;color:#475569;direction:rtl;text-align:right;">
            <thead><tr style="color:#64748b;border-bottom:1px solid #e2e8f0;">
              <th style="padding:3px 6px;text-align:right;width:24px;">#</th>
              <th style="padding:3px 6px;text-align:right;">الصنف</th>
              <th style="padding:3px 6px;text-align:center;">الكمية</th>
              <th style="padding:3px 6px;text-align:center;">السعر</th>
              <th style="padding:3px 6px;text-align:center;">الإجمالي</th>
            </tr></thead>
            <tbody>${itemRows}</tbody>
          </table>
        </td>
      </tr>` : '';
    return `
      <tr style="background:${idx % 2 ? '#fafafa' : '#ffffff'};">
        <td style="padding:6px;text-align:center;font-size:11px;color:#64748b;width:80px;">${arabicDate(e.date)}</td>
        <td style="padding:6px;text-align:center;font-family:monospace;font-size:11px;color:#475569;width:110px;">${e.op_no || '—'}</td>
         <td style="padding:6px;text-align:center;font-size:11px;font-weight:700;">${opts.name || '—'}</td>
         <td style="padding:6px;text-align:right;font-size:12px;">
          <strong>${e.description || e.type || '—'}${method}</strong>
          ${extra ? `<div style="font-size:10px;color:#64748b;margin-top:2px;">${extra}</div>` : ''}
        </td>
         <td style="padding:6px;text-align:center;font-size:11px;font-weight:700;">${e.created_by_name || '—'}</td>
        <td style="padding:6px;text-align:center;font-weight:700;color:${Number(e.debit) > 0 ? BRAND.red : '#cbd5e1'};width:85px;">${Number(e.debit) > 0 ? money(e.debit) : '—'}</td>
        <td style="padding:6px;text-align:center;font-weight:700;color:${Number(e.credit) > 0 ? BRAND.green : '#cbd5e1'};width:85px;">${Number(e.credit) > 0 ? money(e.credit) : '—'}</td>
        <td style="padding:6px;text-align:center;font-weight:800;color:${BRAND.dark};width:85px;">${money(e.balance)}</td>
      </tr>
      ${detailsRow}
    `;
  }).join('');

  // Summary KPI row
  const summaryKpis = [];
  if (opts.totalInvoices != null) summaryKpis.push({ label: opts.kind === 'supplier' ? 'إجمالي المشتريات' : 'إجمالي الفواتير', value: money(opts.totalInvoices), color: BRAND.red });
  if (opts.totalPaid != null) summaryKpis.push({ label: 'إجمالي المدفوع', value: money(opts.totalPaid), color: BRAND.green });
  if (opts.paidOnInvoices != null) summaryKpis.push({ label: 'مدفوع عند التوريد', value: money(opts.paidOnInvoices), color: '#0ea5e9' });
  if (opts.invoiceCreditRemaining != null) summaryKpis.push({ label: 'آجل الفواتير', value: money(opts.invoiceCreditRemaining), color: '#7c3aed' });
  if (opts.totalReturns != null) summaryKpis.push({ label: 'إجمالي المرتجعات', value: money(opts.totalReturns), color: BRAND.amber });
  summaryKpis.push({ label: 'الرصيد النهائي', value: money(closing), color: status.code === 'PAID' ? BRAND.green : BRAND.red });

  const kpisHtml = summaryKpis.map((k) => `
    <div style="flex:1;background:linear-gradient(135deg,${k.color} 0%,${BRAND.dark} 100%);color:#fff;padding:11px 14px;border-radius:10px;text-align:center;box-shadow:0 3px 8px rgba(15,23,42,.18);">
      <div style="font-size:10px;opacity:.85;margin-bottom:3px;">${k.label}</div>
      <div style="font-size:18px;font-weight:900;">${k.value} <span style="font-size:11px;opacity:.85;">ر.ي</span></div>
    </div>
  `).join('');

  const html = `
    <div dir="rtl" style="position:relative;padding:0 0 18px;background:#fff;direction:rtl;text-align:right;">
      ${brandHeaderHtml({
        title: opts.title || 'كشف حساب',
        voucherNo: opts.name,
        dateLabel: opts.dateFrom && opts.dateTo
          ? `${arabicDate(opts.dateFrom)} → ${arabicDate(opts.dateTo)}`
          : 'كل المعاملات',
      })}

      ${stampHtml(status)}

      <div dir="rtl" style="padding:18px 24px;display:flex;gap:16px;direction:rtl;text-align:right;">
        <div style="flex:1;">
          <div style="display:grid;grid-template-columns:1fr 1fr;gap:6px;">
            ${infoRow('الاسم', opts.name)}
            ${infoRow('الهاتف', opts.phone || '—')}
            ${infoRow('الفترة', opts.dateFrom && opts.dateTo
              ? `${arabicDate(opts.dateFrom)} → ${arabicDate(opts.dateTo)}`
              : 'كل المعاملات')}
            ${infoRow('الرصيد الافتتاحي', `${money(opening)} ر.ي`)}
          </div>
        </div>
        ${qr ? `<img src="${qr}" style="width:88px;height:88px;border:5px solid ${BRAND.primary};border-radius:10px;align-self:flex-start;" />` : ''}
      </div>

      <div style="padding:0 24px;display:flex;flex-wrap:wrap;gap:8px;margin-bottom:14px;">${kpisHtml}</div>

      <div style="margin:0 24px;border-radius:10px;overflow:hidden;border:1px solid #e2e8f0;">
        <table dir="rtl" style="width:100%;border-collapse:collapse;direction:rtl;text-align:right;">
          <thead>
            <tr style="background:${BRAND.dark};color:#fff;font-size:12px;">
              <th style="padding:9px;text-align:center;">التاريخ</th>
              <th style="padding:9px;text-align:center;">رقم العملية</th>
              <th style="padding:9px;text-align:center;">الطرف</th>
              <th style="padding:9px;text-align:right;">البيان</th>
              <th style="padding:9px;text-align:center;">المسجل بواسطة</th>
              <th style="padding:9px;text-align:center;color:#fca5a5;">مدين</th>
              <th style="padding:9px;text-align:center;color:#86efac;">دائن</th>
              <th style="padding:9px;text-align:center;color:#fcd34d;">الرصيد</th>
            </tr>
          </thead>
          <tbody>${rowsHtml || `<tr><td colspan="8" style="padding:30px;text-align:center;color:#94a3b8;">لا توجد عمليات في هذه الفترة</td></tr>`}</tbody>
        </table>
      </div>

      <div style="margin:14px 24px 0;">
        ${totalsCard({
          label: 'الرصيد الختامي',
          value: money(closing),
          color: status.code === 'PAID' ? BRAND.green : BRAND.red,
        })}
      </div>

      ${footerHtml()}
    </div>
  `;

  const el = mountOffscreen(html, 297);
  try {
    await htmlToPdfDownload(el, `statement_${(opts.name || 'party').replace(/\s+/g, '_')}.pdf`,
      { orientation: 'l', format: 'a4' });
  } finally {
    document.body.removeChild(el);
  }
}

// ====================== CUSTOMER SUMMARY STATEMENT PDF ======================
/**
 * Customer summary statement PDF matching the customer account summary UI.
 * The detailed statement remains available through exportStatementPDF.
 */
export async function exportCustomerSummaryPDF(opts) {
  const entries = opts.entries || [];
  const closing = opts.closing ?? opts.balance ?? 0;
  const opening = opts.opening ?? 0;
  const rowsHtml = entries.length ? entries.map((e, index) => `
    <tr style="background:${index % 2 ? '#fafafa' : '#ffffff'};">
      <td style="padding:8px;text-align:center;">${arabicDate(e.date)}</td>
      <td style="padding:8px;text-align:center;font-family:monospace;">${e.op_no || '—'}</td>
      <td style="padding:8px;text-align:right;font-weight:700;">${e.description || e.type || '—'}</td>
      <td style="padding:8px;text-align:center;color:${Number(e.debit) > 0 ? BRAND.red : '#94a3b8'};">${Number(e.debit) > 0 ? money(e.debit) : '—'}</td>
      <td style="padding:8px;text-align:center;color:${Number(e.credit) > 0 ? BRAND.green : '#94a3b8'};">${Number(e.credit) > 0 ? money(e.credit) : '—'}</td>
      <td style="padding:8px;text-align:center;font-weight:800;">${money(e.balance)}</td>
    </tr>`).join('') : `<tr><td colspan="6" style="padding:30px;text-align:center;color:#94a3b8;">لا توجد عمليات في هذه الفترة</td></tr>`;
  const cards = [
    ['الرصيد الافتتاحي', opening, '#2563eb'],
    ['إجمالي الفواتير', opts.totalInvoices, BRAND.red],
    ['إجمالي المسدد', opts.totalPaid, BRAND.green],
    ['إجمالي المرتجعات', opts.totalReturns, BRAND.amber],
    ['الرصيد الحالي', closing, Number(closing) > 0 ? BRAND.red : BRAND.green],
  ].filter(([, value]) => value != null).map(([label, value, color]) => `
    <div style="flex:1;background:linear-gradient(135deg,${color},${BRAND.dark});color:#fff;padding:12px;border-radius:10px;text-align:center;">
      <div style="font-size:10px;opacity:.85;">${label}</div><div style="font-size:18px;font-weight:900;margin-top:3px;">${money(value)} <span style="font-size:11px;">ر.ي</span></div>
    </div>`).join('');
  const periodLabel = opts.dateFrom && opts.dateTo ? `${arabicDate(opts.dateFrom)} → ${arabicDate(opts.dateTo)}` : 'كل المعاملات';
  const html = `
    <div dir="rtl" style="background:#fff;padding-bottom:18px;direction:rtl;unicode-bidi:plaintext;text-align:right;">
      ${brandHeaderHtml({ title: opts.title || 'كشف حساب عميل مختصر', voucherNo: opts.name || '', dateLabel: periodLabel })}
      <div style="padding:18px 24px;display:grid;grid-template-columns:1fr 1fr;gap:8px;font-size:12px;">
        ${infoRow('اسم العميل', opts.name || '—')}${infoRow('رقم الجوال', opts.phone || '—')}
        ${infoRow('الفترة', periodLabel)}${infoRow('الرصيد الختامي', `${money(closing)} ر.ي`)}
      </div>
      <div style="padding:0 24px 14px;display:flex;gap:8px;">${cards}</div>
      <div style="margin:0 24px;border:1px solid #e2e8f0;border-radius:10px;overflow:hidden;">
        <table style="width:100%;border-collapse:collapse;font-size:11px;">
          <thead><tr style="background:${BRAND.dark};color:#fff;"><th style="padding:9px;">التاريخ</th><th style="padding:9px;">رقم العملية</th><th style="padding:9px;text-align:right;">البيان</th><th style="padding:9px;">مدين</th><th style="padding:9px;">دائن</th><th style="padding:9px;">الرصيد</th></tr></thead>
          <tbody>${rowsHtml}</tbody>
        </table>
      </div>
      ${footerHtml()}
    </div>`;
  const el = mountOffscreen(html, 297);
  try {
    await htmlToPdfDownload(el, `customer_summary_${(opts.name || 'customer').replace(/\s+/g, '_')}.pdf`, { orientation: 'l', format: 'a4' });
  } finally {
    document.body.removeChild(el);
  }
}
// ====================== SUPPLIER SUMMARY STATEMENT PDF ======================
export async function exportSupplierSummaryPDF(opts) {
  const supplier = opts.supplier || {};
  const summary = opts.summary || {};
  const movements = opts.movements || [];
  const period = opts.period || {};
  const periodLabel = `من ${period.from || 'البداية'} إلى ${period.to || 'حتى الآن'}`;
  const rowsHtml = movements.length ? movements.map((movement, index) => `
    <tr style="background:${index % 2 ? '#fafafa' : '#ffffff'};">
      <td style="padding:8px;text-align:center;">${arabicDate(movement.date)}</td>
      <td style="padding:8px;text-align:center;font-weight:700;color:${movement.movement_type === 'دفعة للتاجر' ? BRAND.green : BRAND.red};">${movement.movement_type || '—'}</td>
      <td style="padding:8px;text-align:center;font-family:monospace;">${movement.invoice_no || '—'}</td>
      <td style="padding:8px;text-align:center;font-family:monospace;">${movement.payment_no || '—'}</td>
      <td style="padding:8px;text-align:center;font-weight:800;">${money(movement.amount)} ر.ي</td>
      <td style="padding:8px;text-align:center;font-weight:800;color:${Number(movement.balance_after) < 0 ? BRAND.red : BRAND.dark};">${money(movement.balance_after)} ر.ي</td>
    </tr>`).join('') : `<tr><td colspan="6" style="padding:30px;text-align:center;color:#94a3b8;">لا توجد حركات في الفترة المحددة</td></tr>`;
  const kpis = [
    ['إجمالي فواتير الشراء', summary.total_invoices, BRAND.red],
    ['إجمالي الدفعات للتاجر', summary.total_payments, BRAND.green],
    ['المستحق للتاجر', summary.balance, '#7c3aed'],
  ].map(([label, value, color]) => `<div style="flex:1;background:linear-gradient(135deg,${color},${BRAND.dark});color:#fff;padding:12px;border-radius:10px;text-align:center;"><div style="font-size:10px;opacity:.85;">${label}</div><div style="font-size:18px;font-weight:900;margin-top:3px;">${money(value)} <span style="font-size:11px;">ريال</span></div></div>`).join('');
  const html = `
    <div dir="rtl" style="background:#fff;padding-bottom:18px;direction:rtl;unicode-bidi:plaintext;text-align:right;">
      ${brandHeaderHtml({ title: 'ملخص كشف حساب تاجر', voucherNo: opts.reportNo || '', dateLabel: periodLabel })}
      <div style="padding:18px 24px;display:grid;grid-template-columns:1fr 1fr;gap:8px;font-size:12px;">
        ${infoRow('اسم التاجر', supplier.name || '—')}
        ${infoRow('العنوان', supplier.address || '—')}
        ${infoRow('رقم الجوال', supplier.phone || '—')}
        ${infoRow('رقم الكشف', opts.reportNo || '—')}
        ${infoRow('تاريخ الإصدار', arabicDate(opts.issuedAt))}
        ${infoRow('الفترة', periodLabel)}
      </div>
      <div style="padding:0 24px 14px;display:flex;gap:8px;">${kpis}</div>
      <div style="margin:0 24px;border:1px solid #e2e8f0;border-radius:10px;overflow:hidden;">
        <table dir="rtl" style="width:100%;border-collapse:collapse;font-size:11px;direction:rtl;unicode-bidi:plaintext;text-align:right;">
          <thead><tr style="background:${BRAND.dark};color:#fff;"><th style="padding:9px;">تاريخ الحركة</th><th style="padding:9px;">نوع الحركة</th><th style="padding:9px;">رقم الفاتورة</th><th style="padding:9px;">رقم الدفعة</th><th style="padding:9px;">المبلغ</th><th style="padding:9px;">الرصيد</th></tr></thead>
          <tbody>${rowsHtml}</tbody>
        </table>
      </div>
      <div style="margin:14px 24px;padding:14px;background:#f8fafc;border:1px solid #cbd5e1;border-radius:10px;font-size:12px;line-height:1.9;">
        <strong>الملخص النهائي</strong><br>
        إجمالي عدد الفواتير: <strong>${summary.invoice_count || 0}</strong> — إجمالي قيمة فواتير الشراء: <strong>${money(summary.total_invoices)} ريال</strong><br>
        إجمالي عدد الدفعات: <strong>${summary.payment_count || 0}</strong> — إجمالي الدفعات للتاجر: <strong>${money(summary.total_payments)} ريال</strong><br>
        المستحق للتاجر: <strong>${money(summary.balance)} ريال</strong>
      </div>
      ${footerHtml()}
    </div>`;
  const el = mountOffscreen(html, 297);
  try {
    await htmlToPdfDownload(el, `supplier_summary_${(supplier.name || 'supplier').replace(/\\s+/g, '_')}.pdf`, { orientation: 'l', format: 'a4' });
  } finally {
    document.body.removeChild(el);
  }
}

// ====================== DAILY/MONTHLY REPORT PDF ======================
export async function exportDailyReportPDF(opts) {
  const qr = await qrDataUrl(`RPT|${opts.title}|${opts.dateLabel}`);
  const kpiColors = {
    green: BRAND.green, amber: BRAND.amber, rose: BRAND.red, blue: '#2563eb', purple: '#7c3aed',
  };
  const kpisHtml = (opts.kpis || []).map((k) => `
    <div style="flex:1;padding:13px;background:linear-gradient(135deg,${kpiColors[k.color] || BRAND.dark} 0%,${BRAND.dark} 100%);color:#fff;border-radius:10px;text-align:center;box-shadow:0 4px 10px rgba(15,23,42,.18);">
      <div style="font-size:11px;opacity:.85;margin-bottom:3px;">${k.label}</div>
      <div style="font-size:20px;font-weight:900;">${k.value}</div>
    </div>
  `).join('');

  const colsHtml = (opts.columns || []).map((c) => `<th style="padding:9px;text-align:center;border:1px solid #94a3b8;">${c}</th>`).join('');
  const rowsHtml = (opts.rows || []).map((r, idx) => `
    <tr style="background:${idx % 2 ? '#fafafa' : '#ffffff'};">
       ${r.map((v) => `<td style="padding:7px;text-align:center;font-size:11.5px;border:1px solid #cbd5e1;vertical-align:top;">${v ?? '—'}</td>`).join('')}
    </tr>
  `).join('');
  const grandHtml = opts.grandRow ? `
    <tfoot>
      <tr style="background:${BRAND.primary};color:#fff;font-weight:800;">
         ${opts.grandRow.map((v) => `<td style="padding:9px;text-align:center;border:1px solid #b45309;">${v ?? ''}</td>`).join('')}
      </tr>
    </tfoot>
  ` : '';

  const html = `
    <div dir="rtl" style="padding:0 0 18px;background:#fff;">
      ${brandHeaderHtml({ title: opts.title, voucherNo: opts.dateLabel })}

      <div style="padding:18px 24px;display:flex;gap:14px;align-items:flex-start;">
        <div style="flex:1;display:flex;gap:8px;">${kpisHtml}</div>
        ${qr ? `<img src="${qr}" style="width:88px;height:88px;border:5px solid ${BRAND.primary};border-radius:10px;" />` : ''}
      </div>

      <div style="margin:0 24px;border-radius:10px;overflow:hidden;border:1px solid #e2e8f0;">
        <table dir="rtl" style="width:100%;border-collapse:collapse;">
          <thead><tr style="background:${BRAND.dark};color:#fff;font-size:12px;">${colsHtml}</tr></thead>
          <tbody>${rowsHtml || `<tr><td colspan="${(opts.columns || []).length}" style="padding:30px;text-align:center;color:#94a3b8;">لا توجد بيانات</td></tr>`}</tbody>
          ${grandHtml}
        </table>
      </div>

      ${footerHtml()}
    </div>
  `;

  const el = mountOffscreen(html, 297);
  try {
    await htmlToPdfDownload(el, `${(opts.title || 'report').replace(/\s+/g, '_')}.pdf`,
      { orientation: 'l', format: 'a4' });
  } finally {
    document.body.removeChild(el);
  }
}

// ====================== THERMAL RECEIPT (58mm / 80mm) ======================
/**
 * Compact receipt for thermal printers.
 * @param {Object} opts
 *   - widthMm: 58 | 80
 *   - title, voucherNo, dateISO, storeName, storePhone
 *   - items, total, paid, remaining, paymentMethod
 *   - customerName, cashierName, notes
 */
export async function exportThermalReceiptPDF(opts) {
  const { jsPDF, html2canvas } = await loadPdfDependencies();
  const widthMm = opts.widthMm === 58 ? 58 : 80;
  const accent = opts.accent || BRAND.primary;
  const items = opts.items || [];
  const total = Number(opts.total || 0);
  const paid = opts.paid != null ? Number(opts.paid) : null;
  const remaining = opts.remaining != null ? Number(opts.remaining)
                   : (paid != null ? total - paid : null);

  if (!opts.skipValidation && items.length > 0) {
    const v = validateInvoice({ items, total, paid, remaining });
    if (!v.ok) throw new Error('تعذّر إنشاء الإيصال: ' + v.errors.join(' • '));
  }

  const status = (paid != null) ? paymentStatus(total, paid) : null;
  const qr = await qrDataUrl(`${opts.voucherNo}|${total}`, 80);

  // Tighter typography for thermal
  const html = `
    <div style="padding:8px;background:#fff;font-family:'Tajawal','Cairo','Noto Sans Arabic',monospace;font-size:11px;color:#0f172a;">
      <div style="text-align:center;border-bottom:1.5px dashed #000;padding-bottom:7px;margin-bottom:6px;">
        <img src="${STORE_LOGO_DATA_URL}" alt="شعار المتجر" style="width:34px;height:34px;display:block;margin:0 auto 4px;border-radius:9px;" />
        <div style="font-size:14px;font-weight:900;">${opts.storeName || BRAND.name}</div>
        <div style="font-size:9px;color:#475569;">${BRAND.address}</div>
        ${opts.storePhone ? `<div style="font-size:10px;">📞 ${opts.storePhone}</div>` : ''}
        <div style="font-size:12px;font-weight:700;margin-top:3px;">${opts.title || 'فاتورة مبيعات'}</div>
      </div>

      <div style="font-size:10.5px;line-height:1.5;">
        <div style="display:flex;justify-content:space-between;"><span>رقم:</span><strong>${opts.voucherNo || '—'}</strong></div>
        <div style="display:flex;justify-content:space-between;"><span>التاريخ:</span><span>${arabicDateTime(opts.dateISO)}</span></div>
        ${opts.cashierName ? `<div style="display:flex;justify-content:space-between;"><span>الكاشير:</span><span>${opts.cashierName}</span></div>` : ''}
        ${opts.customerName ? `<div style="display:flex;justify-content:space-between;"><span>العميل:</span><span>${opts.customerName}</span></div>` : ''}
        ${opts.paymentMethod ? `<div style="display:flex;justify-content:space-between;"><span>الدفع:</span><span>${opts.paymentMethod}</span></div>` : ''}
      </div>

      <div style="border-top:1.5px dashed #000;border-bottom:1.5px dashed #000;margin:6px 0;padding:5px 0;">
        ${items.map((it) => {
          const qty = Number(it.quantity || 0);
          const price = Number(it.unit_price ?? it.unit_cost ?? 0);
          const lineTotal = Number(it.total ?? (qty * price));
          return `
            <div style="margin-bottom:4px;">
              <div style="font-weight:700;font-size:11px;">${it.name || it.product_name || '—'}</div>
              <div style="display:flex;justify-content:space-between;font-size:10.5px;">
                <span>${fmtInt(qty)} × ${money(price)}</span>
                <strong>${money(lineTotal)}</strong>
              </div>
            </div>
          `;
        }).join('')}
      </div>

      <div style="font-size:11.5px;font-weight:700;">
        <div style="display:flex;justify-content:space-between;padding:2px 0;">
          <span>الإجمالي:</span><span>${money(total)} ر.ي</span>
        </div>
        ${paid != null ? `
          <div style="display:flex;justify-content:space-between;padding:2px 0;color:${BRAND.green};">
            <span>المدفوع:</span><span>${money(paid)} ر.ي</span>
          </div>
          <div style="display:flex;justify-content:space-between;padding:2px 0;color:${remaining > 0.01 ? BRAND.red : BRAND.green};">
            <span>المتبقي:</span><span>${money(remaining || 0)} ر.ي</span>
          </div>
        ` : ''}
      </div>

      ${status ? `
        <div style="text-align:center;margin-top:6px;padding:4px;border:2px solid ${status.color};color:${status.color};font-weight:900;font-size:12px;border-radius:4px;">
          ${status.label}
        </div>
      ` : ''}

      ${opts.notes ? `
        <div style="margin-top:6px;padding:5px;background:#fffbeb;border-right:3px solid ${accent};font-size:10px;">
          <strong>ملاحظات:</strong> ${opts.notes}
        </div>
      ` : ''}

      <div style="text-align:center;margin-top:8px;">
        ${qr ? `<img src="${qr}" style="width:70px;height:70px;" />` : ''}
        <div style="font-size:9px;margin-top:4px;color:#475569;">شكراً لتسوّقكم معنا</div>
        <div style="font-size:8.5px;margin-top:2px;color:#94a3b8;">${arabicDateTime(new Date())}</div>
      </div>
    </div>
  `;

  // Calculate dynamic height: thermal printers use roll paper. Use a tall format.
  const el = mountOffscreen(html, widthMm);
  // wait one tick for images to load
  await new Promise((r) => setTimeout(r, 200));
  try {
    const canvas = await html2canvas(el, {
      scale: 2,
      backgroundColor: '#ffffff',
      windowWidth: el.scrollWidth,
      windowHeight: el.scrollHeight,
    });
    const heightMm = Math.max(80, (canvas.height * widthMm) / canvas.width);
    const pdf = new jsPDF({ orientation: 'p', unit: 'mm', format: [widthMm, heightMm], compress: true });
    pdf.addImage(canvas.toDataURL('image/png'), 'PNG', 0, 0, widthMm, heightMm, undefined, 'FAST');
    pdf.save(`receipt_${widthMm}mm_${opts.voucherNo || 'r'}.pdf`);
  } finally {
    document.body.removeChild(el);
  }
}
