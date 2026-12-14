import React, { lazy, Suspense } from 'react';
import './App.css';
import './print.css';
import { BrowserRouter, Routes, Route, Navigate } from 'react-router-dom';
import { AuthProvider, useAuth } from './context/AuthContext';
import { Toaster } from './components/ui/toaster';

// Pages
import Login from './pages/Login';
import Dashboard from './pages/Dashboard';
import POS from './pages/POS';
const SalesDaily = lazy(() => import('./pages/SalesDaily'));
const Sales = lazy(() => import('./pages/Sales'));
const Products = lazy(() => import('./pages/Products'));
const Customers = lazy(() => import('./pages/Customers'));
const CustomerDetail = lazy(() => import('./pages/CustomerDetail'));
const Expenses = lazy(() => import('./pages/Expenses'));
const Employees = lazy(() => import('./pages/Employees'));
const Reports = lazy(() => import('./pages/Reports'));
const Settings = lazy(() => import('./pages/Settings'));
const Purchases = lazy(() => import('./pages/Purchases'));
const SupplierDetail = lazy(() => import('./pages/SupplierDetail'));
const SupplierSummaryStatement = lazy(() => import('./pages/SupplierSummaryStatement'));
const Approvals = lazy(() => import('./pages/Approvals'));
const Returns = lazy(() => import('./pages/Returns'));
const ManagerDashboard = lazy(() => import('./pages/ManagerDashboard'));
const AuditLogs = lazy(() => import('./pages/AuditLogs'));
const DayClose = lazy(() => import('./pages/DayClose'));
const CashierClose = lazy(() => import('./pages/CashierClose'));
const Backups = lazy(() => import('./pages/Backups'));
const StockAlerts = lazy(() => import('./pages/StockAlerts'));
const Wallets = lazy(() => import('./pages/Wallets'));
const InventoryAudits = lazy(() => import('./pages/InventoryAudits'));
const TelegramReportLogs = lazy(() => import('./pages/TelegramReportLogs'));

// Layout
import Sidebar from './components/layout/Sidebar';
import Header from './components/layout/Header';

const ProtectedRoute = ({ children }) => {
  const { isAuthenticated, loading } = useAuth();

  if (loading) {
    return (
      <div className="min-h-screen flex items-center justify-center">
        <div className="text-xl text-gray-600">جاري التحميل...</div>
      </div>
    );
  }

  if (!isAuthenticated) {
    return <Navigate to="/login" replace />;
  }

  return children;
};

const CashierGuardOrDashboard = () => {
  const { user } = useAuth();
  if (user?.role === 'admin')   return <ManagerDashboard />;  // Advanced financial dashboard for admin
  return <Dashboard />;  // Manager and cashier daily operational dashboard
};

const DashboardLayout = ({ children }) => {
  const isPosPage = React.isValidElement(children) && children.type === POS;
  const [sidebarOpen, setSidebarOpen] = React.useState(true);

  const content = isPosPage
    ? React.cloneElement(children, {
        sidebarOpen,
        onToggleSidebar: () => setSidebarOpen((open) => !open),
      })
    : children;

  return (
    <div className="app-shell flex h-screen" dir="rtl">
      {sidebarOpen && <Sidebar />}
      <div className="flex-1 flex flex-col overflow-hidden">
        <Header />
        <main className="flex-1 overflow-y-auto">
          {content}
        </main>
      </div>
    </div>
  );
};

const PageLoading = () => (
  <div className="min-h-[240px] flex items-center justify-center">
    <div className="text-lg text-gray-600">جاري تحميل الصفحة...</div>
  </div>
);

function App() {
  return (
    <AuthProvider>
      <BrowserRouter>
        <Suspense fallback={<PageLoading />}>
          <Routes>
            <Route path="/login" element={<Login />} />
          
          <Route
            path="/dashboard"
            element={
              <ProtectedRoute>
                <DashboardLayout>
                  <CashierGuardOrDashboard />
                </DashboardLayout>
              </ProtectedRoute>
            }
          />
          
          <Route
            path="/dashboard/pos"
            element={
              <ProtectedRoute>
                <DashboardLayout>
                  <POS />
                </DashboardLayout>
              </ProtectedRoute>
            }
          />
          
          <Route
            path="/dashboard/sales/daily"
            element={
              <ProtectedRoute>
                <DashboardLayout>
                  <SalesDaily />
                </DashboardLayout>
              </ProtectedRoute>
            }
          />
          
          <Route
            path="/dashboard/sales"
            element={
              <ProtectedRoute>
                <DashboardLayout>
                  <Sales />
                </DashboardLayout>
              </ProtectedRoute>
            }
          />
          
          <Route
            path="/dashboard/products"
            element={
              <ProtectedRoute>
                <DashboardLayout>
                  <Products />
                </DashboardLayout>
              </ProtectedRoute>
            }
          />

          <Route
            path="/dashboard/stock-alerts"
            element={
              <ProtectedRoute>
                <DashboardLayout>
                  <StockAlerts />
                </DashboardLayout>
              </ProtectedRoute>
            }
          />

          <Route
            path="/dashboard/wallets"
            element={
              <ProtectedRoute>
                <DashboardLayout>
                  <Wallets />
                </DashboardLayout>
              </ProtectedRoute>
            }
          />
          
          <Route
            path="/dashboard/customers"
            element={
              <ProtectedRoute>
                <DashboardLayout>
                  <Customers />
                </DashboardLayout>
              </ProtectedRoute>
            }
          />
          
          <Route
            path="/dashboard/customers/:id"
            element={
              <ProtectedRoute>
                <DashboardLayout>
                  <CustomerDetail />
                </DashboardLayout>
              </ProtectedRoute>
            }
          />
          
          <Route
            path="/dashboard/expenses"
            element={
              <ProtectedRoute>
                <DashboardLayout>
                  <Expenses />
                </DashboardLayout>
              </ProtectedRoute>
            }
          />
          
          <Route
            path="/dashboard/purchases"
            element={
              <ProtectedRoute>
                <DashboardLayout>
                  <Purchases />
                </DashboardLayout>
              </ProtectedRoute>
            }
          />
          
          <Route
            path="/dashboard/suppliers/:id"
            element={
              <ProtectedRoute>
                <DashboardLayout>
                  <SupplierDetail />
                </DashboardLayout>
              </ProtectedRoute>
            }
          />

          <Route
            path="/dashboard/suppliers/:id/summary"
            element={
              <ProtectedRoute>
                <DashboardLayout>
                  <SupplierSummaryStatement />
                </DashboardLayout>
              </ProtectedRoute>
            }
          />
          
          <Route
            path="/dashboard/employees"
            element={
              <ProtectedRoute>
                <DashboardLayout>
                  <Employees />
                </DashboardLayout>
              </ProtectedRoute>
            }
          />
          
          <Route
            path="/dashboard/reports"
            element={
              <ProtectedRoute>
                <DashboardLayout>
                  <Reports />
                </DashboardLayout>
              </ProtectedRoute>
            }
          />
          
          <Route
            path="/dashboard/settings"
            element={
              <ProtectedRoute>
                <DashboardLayout>
                  <Settings />
                </DashboardLayout>
              </ProtectedRoute>
            }
          />
          
          <Route
            path="/dashboard/approvals"
            element={
              <ProtectedRoute>
                <DashboardLayout>
                  <Approvals />
                </DashboardLayout>
              </ProtectedRoute>
            }
          />
          
          <Route
            path="/dashboard/returns"
            element={
              <ProtectedRoute>
                <DashboardLayout>
                  <Returns />
                </DashboardLayout>
              </ProtectedRoute>
            }
          />

          <Route path="/dashboard/audit-logs"
            element={<ProtectedRoute><DashboardLayout><AuditLogs /></DashboardLayout></ProtectedRoute>} />
          <Route path="/dashboard/day-close"
            element={<ProtectedRoute><DashboardLayout><DayClose /></DashboardLayout></ProtectedRoute>} />
          <Route path="/dashboard/shift-close"
            element={<ProtectedRoute><DashboardLayout><CashierClose /></DashboardLayout></ProtectedRoute>} />
          <Route path="/dashboard/backups"
            element={<ProtectedRoute><DashboardLayout><Backups /></DashboardLayout></ProtectedRoute>} />
          <Route path="/dashboard/inventory-audits"
            element={<ProtectedRoute><DashboardLayout><InventoryAudits /></DashboardLayout></ProtectedRoute>} />
          <Route path="/dashboard/telegram-report-logs"
            element={<ProtectedRoute><DashboardLayout><TelegramReportLogs /></DashboardLayout></ProtectedRoute>} />
          
          <Route path="/" element={<Navigate to="/dashboard" replace />} />
          <Route path="*" element={<Navigate to="/dashboard" replace />} />
          </Routes>
        </Suspense>
        <Toaster />
      </BrowserRouter>
    </AuthProvider>
  );
}

export default App;
