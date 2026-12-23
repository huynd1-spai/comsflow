import { MutationCache, QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { BrowserRouter, Navigate, Route, Routes } from 'react-router-dom'
import AppShell from './components/shell/AppShell'
import ReturnsShell from './components/returns-shell'
import ProductionShell from './components/production-shell'
import { Spinner, Toaster, toast } from './components/ui'
import AccountSettings from './pages/AccountSettings'
import { AuthProvider, useAuth } from './context/AuthContext'
import { PeriodProvider } from './context/PeriodContext'
import Home from './pages/Home'
import Login from './pages/Login'
import Overview from './pages/finance/Overview'
import Retail from './pages/finance/Retail'
import Costs from './pages/finance/Costs'
import Expenses from './pages/finance/Expenses'
import Settings from './pages/finance/Settings'
import Imports from './pages/finance/Imports'
import Tiktok from './pages/finance/Tiktok'
import Shopee from './pages/finance/Shopee'
import Reports from './pages/finance/Reports'
import Cashbook from './pages/finance/Cashbook'
import Reconcile from './pages/finance/Reconcile'
import Alerts from './pages/finance/Alerts'
import Products from './pages/master/Products'
import Shops from './pages/master/Shops'
import Warehouses from './pages/master/Warehouses'
import Partners from './pages/master/Partners'
import Accounts from './pages/master/Accounts'
import MasterConfig from './pages/master/Config'
import OrdersOverview from './pages/orders/OrdersOverview'
import OrdersList from './pages/orders/OrdersList'
import SalesOrders from './pages/orders/SalesOrders'
import WmsScan from './pages/wms/Scan'
import WmsShipments from './pages/wms/Shipments'
import WmsReconcile from './pages/wms/Reconcile'
import WmsHandovers from './pages/wms/Handovers'
import WmsReports from './pages/wms/Reports'
import WmsStaff from './pages/wms/Staff'
import WmsDataTasks from './pages/wms/DataTasks'
import MarketingOverview from './pages/marketing/Overview'
import MarketingKocs from './pages/marketing/Kocs'
import MarketingAgencies from './pages/marketing/Agencies'
import MarketingCampaigns from './pages/marketing/Campaigns'
import MarketingSamples from './pages/marketing/Samples'
import MarketingContent from './pages/marketing/Content'
import MarketingDataCenter from './pages/marketing/DataCenter'
import MarketingPayments from './pages/marketing/Payments'
import MarketingBudget from './pages/marketing/Budget'
import MarketingKoc360 from './pages/marketing/Koc360'
import MarketingMatching from './pages/marketing/Matching'
import MarketingComparison from './pages/marketing/Comparison'
import MarketingStaff from './pages/marketing/Staff'
import MarketingProducts from './pages/marketing/Products'
import ReturnsOverview from './pages/returns/Overview'
import ReturnsHome from './pages/returns/Home'
import ReturnsTickets from './pages/returns/Tickets'
import ReturnsGuide from './pages/returns/Guide'
import ReturnsImportData from './pages/returns/ImportData'
import ReturnsReceiving from './pages/returns/Receiving'
import ReturnsInspection from './pages/returns/Inspection'
import ReturnsReconcile from './pages/returns/Reconcile'
import ReturnsAftercare from './pages/returns/Aftercare'
import ReturnsConfig from './pages/returns/Config'
import ProductionForecast from './pages/production/Forecast'
import ProductionOrders from './pages/production/Orders'
import ProductionHistory from './pages/production/History'
import ProductionAnalysis from './pages/production/Analysis'
import ProductionStock from './pages/production/Stock'
import ProductionConfig from './pages/production/Config'
import ProductionDashboard from './pages/production/Dashboard'
import ProductionSamples from './pages/production/Samples'
import ProductionReceiving from './pages/production/Receiving'
import ProductionQc from './pages/production/Qc'
import ProductionDefects from './pages/production/Defects'
import ProductionFormula from './pages/production/Formula'
import ProductionQcCriteria from './pages/production/QcCriteria'
import ProductionPermissions from './pages/production/Permissions'
import ProductionWorkshops from './pages/production/Workshops'
import ProductionLegacy from './pages/production/Legacy'
import ProductionArchive from './pages/production/Archive'
import ProductionDeleted from './pages/production/Deleted'
import ProductionProducts from './pages/production/Products'
import ProductionSettings from './pages/production/Settings'
import BiDashboard from './pages/bi/Dashboard'
import BiKpi from './pages/bi/Kpi'
import BiAlerts from './pages/bi/Alerts'
import BiAudit from './pages/bi/Audit'
import BiDataTools from './pages/bi/DataTools'
import BiApiAccess from './pages/bi/ApiAccess'

const qc = new QueryClient({
  defaultOptions: { queries: { retry: false, refetchOnWindowFocus: false, staleTime: 15_000 } },
  // A save with `meta.success` confirms itself with a toast, only after the server answered without an error.
  mutationCache: new MutationCache({
    onSettled: (_data, error, _vars, _ctx, mutation) => {
      const message = mutation.meta?.success
      if (!error && typeof message === 'string') toast.success(message)
    },
  }),
})

function Gate() {
  const { me, loading, workspace } = useAuth()
  if (loading) return <div className="mx-auto max-w-5xl p-6"><Spinner label="Đang xác thực…" variant="cards" /></div>
  if (!me) return <Login />
  const finance = workspace?.finance_access
  const can = workspace?.can
  return (
    <Routes>
      <Route element={<AppShell />}>
        <Route path="settings" element={<AccountSettings />} />
        <Route index element={<Home />} />
        {finance ? (
          <>
            <Route path="finance" element={<Overview />} />
            <Route path="finance/tiktok" element={<Tiktok />} />
            <Route path="finance/shopee" element={<Shopee />} />
            <Route path="finance/retail" element={<Retail />} />
            <Route path="finance/imports" element={<Imports />} />
            <Route path="finance/costs" element={<Costs />} />
            <Route path="finance/expenses" element={<Expenses />} />
            <Route path="finance/reports" element={<Reports />} />
            <Route path="finance/cashbook" element={<Cashbook />} />
            <Route path="finance/reconcile" element={<Reconcile />} />
            <Route path="finance/alerts" element={<Alerts />} />
            <Route path="finance/settings" element={<Settings />} />
          </>
        ) : null}
        <Route path="master" element={<Navigate to="/master/products" replace />} />
        <Route path="master/products" element={<Products />} />
        <Route path="master/shops" element={<Shops />} />
        <Route path="master/warehouses" element={<Warehouses />} />
        <Route path="master/partners" element={<Partners />} />
        <Route path="master/accounts" element={<Accounts />} />
        <Route path="master/config" element={<MasterConfig />} />
        {workspace?.can.orders_read ? (
          <>
            <Route path="orders" element={<OrdersOverview />} />
            <Route path="orders/list" element={<OrdersList />} />
            <Route path="orders/sales" element={<SalesOrders />} />
          </>
        ) : null}
        {can?.modules?.wms?.read ? (
          <>
            <Route path="wms" element={<WmsScan />} />
            <Route path="wms/shipments" element={<WmsShipments />} />
            <Route path="wms/reconcile" element={<WmsReconcile />} />
            <Route path="wms/handovers" element={<WmsHandovers />} />
            <Route path="wms/reports" element={<WmsReports />} />
            <Route path="wms/staff" element={<WmsStaff />} />
            <Route path="wms/data" element={<WmsDataTasks />} />
          </>
        ) : null}
        {can?.modules?.marketing?.read ? (
          <>
            <Route path="marketing" element={<MarketingOverview />} />
            <Route path="marketing/kocs" element={<MarketingKocs />} />
            <Route path="marketing/agencies" element={<MarketingAgencies />} />
            <Route path="marketing/campaigns" element={<MarketingCampaigns />} />
            <Route path="marketing/samples" element={<MarketingSamples />} />
            <Route path="marketing/content" element={<MarketingContent />} />
            <Route path="marketing/datacenter" element={<MarketingDataCenter />} />
            <Route path="marketing/payments" element={<MarketingPayments />} />
            <Route path="marketing/budget" element={<MarketingBudget />} />
            <Route path="marketing/kocs/:kocId" element={<MarketingKoc360 />} />
            <Route path="marketing/matching" element={<MarketingMatching />} />
            <Route path="marketing/comparison" element={<MarketingComparison />} />
            <Route path="marketing/staff" element={<MarketingStaff />} />
            <Route path="marketing/products" element={<MarketingProducts />} />
          </>
        ) : null}


        {can?.modules?.bi?.read ? (
          <>
            <Route path="bi" element={<BiDashboard />} />
            <Route path="bi/kpi" element={<BiKpi />} />
            <Route path="bi/alerts" element={<BiAlerts />} />
            <Route path="bi/audit" element={<BiAudit />} />
            <Route path="bi/data" element={<BiDataTools />} />
            <Route path="bi/api" element={<BiApiAccess />} />
          </>
        ) : null}
        <Route path="*" element={<Navigate to="/" replace />} />
      </Route>
      {can?.modules?.production?.read ? (
        <Route element={<ProductionShell />}>
          <Route path="production" element={<ProductionDashboard />} />
          <Route path="production/settings" element={<ProductionSettings />} />
          <Route path="production/forecast" element={<ProductionForecast />} />
          <Route path="production/samples" element={<ProductionSamples />} />
          <Route path="production/receiving" element={<ProductionReceiving />} />
          <Route path="production/qc" element={<ProductionQc />} />
          <Route path="production/defects" element={<ProductionDefects />} />
          <Route path="production/formula" element={<ProductionFormula />} />
          <Route path="production/qc-criteria" element={<ProductionQcCriteria />} />
          <Route path="production/permissions" element={<ProductionPermissions />} />
          <Route path="production/workshops" element={<ProductionWorkshops />} />
          <Route path="production/legacy" element={<ProductionLegacy />} />
          <Route path="production/orders" element={<ProductionOrders />} />
          <Route path="production/orders/new" element={<ProductionOrders startNew />} />
          <Route path="production/receipts" element={<Navigate to="/production/receiving" replace />} />
          <Route path="production/auto" element={<Navigate to="/production/legacy" replace />} />
          <Route path="production/history" element={<ProductionHistory />} />
          <Route path="production/analysis" element={<ProductionAnalysis />} />
          <Route path="production/stock" element={<ProductionStock />} />
          <Route path="production/config" element={<ProductionConfig />} />
          <Route path="production/overview" element={<Navigate to="/production" replace />} />
          <Route path="production/archive" element={<ProductionArchive />} />
          <Route path="production/deleted" element={<ProductionDeleted />} />
          <Route path="production/products" element={<ProductionProducts />} />
        </Route>
      ) : null}
      {can?.modules?.returns?.read ? (
        <Route element={<ReturnsShell />}>
          <Route path="returns" element={<ReturnsHome />} />
          <Route path="returns/reports" element={<ReturnsOverview />} />
          <Route path="returns/guide" element={<ReturnsGuide />} />
          <Route path="returns/cases" element={<ReturnsAftercare />} />
          <Route path="returns/import" element={<ReturnsImportData />} />
          <Route path="returns/receiving" element={<ReturnsReceiving />} />
          <Route path="returns/inspection" element={<ReturnsInspection />} />
          <Route path="returns/reconcile" element={<ReturnsReconcile />} />
          <Route path="returns/aftercare" element={<ReturnsTickets />} />
          <Route path="returns/config" element={<ReturnsConfig />} />
        </Route>
      ) : null}
    </Routes>
  )
}

export default function App() {
  return (
    <QueryClientProvider client={qc}>
      <AuthProvider>
        <PeriodProvider>
          <BrowserRouter><Gate /></BrowserRouter>
          <Toaster />
        </PeriodProvider>
      </AuthProvider>
    </QueryClientProvider>
  )
}
