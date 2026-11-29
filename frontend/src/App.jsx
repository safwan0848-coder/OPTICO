import { useCallback, useEffect, useState } from "react";
import { BrowserRouter, Navigate, Route, Routes } from "react-router-dom";
import api from "./api";
import { clearSession, getToken, updateStoredUser } from "./auth";
import CatalogPage from "./pages/Catalog";
import CustomerDetailsPage from "./pages/CustomerDetails";
import CustomerFormPage from "./pages/CustomerForm";
import CustomerReturnDetailsPage from "./pages/CustomerReturnDetails";
import CustomerReturnFormPage from "./pages/CustomerReturnForm";
import CustomersPage from "./pages/Customers";
import DashboardPage from "./pages/Dashboard";
import DailyExpensesPage from "./pages/DailyExpenses";
import LoginPage from "./pages/Login";
import PrescriptionDetailsPage from "./pages/PrescriptionDetails";
import PrescriptionFormPage from "./pages/PrescriptionForm";
import ProductFormPage from "./pages/ProductForm";
import ProductDetailsPage from "./pages/ProductDetails";
import PosCheckoutPage from "./pages/PosCheckout";
import OrdersPage from "./pages/Orders";
import OrderDetailsPage from "./pages/OrderDetails";
import StockPage from "./pages/Stock";
import StockEntryPage from "./pages/StockEntry";
import StockImportPage from "./pages/StockImport";
import StockHistoryPage from "./pages/StockHistory";
import StockTransfersPage from "./pages/StockTransfers";
import StockTransferFormPage from "./pages/StockTransferForm";
import StockTransferDetailsPage from "./pages/StockTransferDetails";
import BranchesPage from "./pages/Branches";
import BranchFormPage from "./pages/BranchForm";
import SuppliersPage from "./pages/Suppliers";
import VendorBillsPage from "./pages/VendorBills";
import VendorBillFormPage from "./pages/VendorBillForm";
import VendorBillDetailsPage from "./pages/VendorBillDetails";

function AuthenticatedRoute({ children, status }) {
  if (status === "checking") {
    return <div role="status" className="auth-loading">Checking your session…</div>;
  }
  return status === "authenticated" ? children : <Navigate to="/login" replace />;
}

function AppRoutes() {
  const [authStatus, setAuthStatus] = useState("checking");
  const [authRevision, setAuthRevision] = useState(0);

  const refreshAuth = useCallback(() => {
    setAuthStatus(getToken() ? "checking" : "anonymous");
    setAuthRevision((revision) => revision + 1);
  }, []);

  useEffect(() => {
    window.addEventListener("optico:auth-change", refreshAuth);
    return () => window.removeEventListener("optico:auth-change", refreshAuth);
  }, [refreshAuth]);

  useEffect(() => {
    let active = true;
    const token = getToken();
    if (!token) {
      setAuthStatus("anonymous");
      return () => {
        active = false;
      };
    }

    setAuthStatus("checking");
    api
      .get("/auth/me/")
      .then(({ data }) => {
        if (!active) return;
        updateStoredUser(data);
        setAuthStatus("authenticated");
      })
      .catch(() => {
        if (!active) return;
        clearSession();
        setAuthStatus("anonymous");
      });

    return () => {
      active = false;
    };
  }, [authRevision]);

  const authenticated = authStatus === "authenticated";
  const protect = (element) => (
    <AuthenticatedRoute status={authStatus}>{element}</AuthenticatedRoute>
  );

  return (
      <Routes>
        <Route
          path="/login"
          element={
            authStatus === "checking" ? (
              <div role="status" className="auth-loading">Checking your session…</div>
            ) : authenticated ? (
              <Navigate to="/stock" replace />
            ) : (
              <LoginPage />
            )
          }
        />
        <Route
          path="/dashboard"
          element={protect(<DashboardPage />)}
        />
        <Route
          path="/pos"
          element={protect(<PosCheckoutPage />)}
        />
        <Route
          path="/expenses"
          element={protect(<DailyExpensesPage />)}
        />
        <Route
          path="/pos/invoices/:invoiceId/returns/new"
          element={protect(<CustomerReturnFormPage />)}
        />
        <Route
          path="/returns/:id"
          element={protect(<CustomerReturnDetailsPage />)}
        />
        <Route
          path="/orders"
          element={protect(<OrdersPage mode="pending" />)}
        />
        <Route
          path="/orders/lab"
          element={protect(<OrdersPage mode="lab" />)}
        />
        <Route
          path="/orders/:id"
          element={protect(<OrderDetailsPage />)}
        />
        <Route
          path="/stock"
          element={protect(<StockPage />)}
        />
        <Route
          path="/stock/add"
          element={protect(<StockEntryPage />)}
        />
        <Route
          path="/stock/import"
          element={protect(<StockImportPage />)}
        />
        <Route
          path="/stock/history"
          element={protect(<StockHistoryPage />)}
        />
        <Route
          path="/transfers"
          element={protect(<StockTransfersPage />)}
        />
        <Route
          path="/transfers/new"
          element={protect(<StockTransferFormPage />)}
        />
        <Route
          path="/transfers/:id"
          element={protect(<StockTransferDetailsPage />)}
        />
        <Route
          path="/settings/branches"
          element={protect(<BranchesPage />)}
        />
        <Route
          path="/settings/branches/new"
          element={protect(<BranchFormPage />)}
        />
        <Route
          path="/settings/branches/:id"
          element={protect(<BranchFormPage />)}
        />
        <Route
          path="/catalog"
          element={protect(<CatalogPage />)}
        />
        <Route
          path="/catalog/new"
          element={protect(<ProductFormPage />)}
        />
        <Route
          path="/catalog/:id"
          element={protect(<ProductDetailsPage />)}
        />
        <Route
          path="/catalog/:id/edit"
          element={protect(<ProductFormPage />)}
        />
        <Route
          path="/customers"
          element={protect(<CustomersPage />)}
        />
        <Route
          path="/customers/new"
          element={protect(<CustomerFormPage />)}
        />
        <Route
          path="/customers/:id"
          element={protect(<CustomerDetailsPage />)}
        />
        <Route
          path="/customers/:id/edit"
          element={protect(<CustomerFormPage />)}
        />
        <Route
          path="/customers/:customerId/prescriptions/new"
          element={protect(<PrescriptionFormPage />)}
        />
        <Route
          path="/prescriptions/:id"
          element={protect(<PrescriptionDetailsPage />)}
        />
        <Route
          path="/customers/:customerId/prescriptions/:prescriptionId/correct"
          element={protect(<PrescriptionFormPage />)}
        />
        <Route
          path="/suppliers"
          element={protect(<SuppliersPage />)}
        />
        <Route
          path="/vendor-bills"
          element={protect(<VendorBillsPage />)}
        />
        <Route
          path="/vendor-bills/new"
          element={protect(<VendorBillFormPage />)}
        />
        <Route
          path="/vendor-bills/:id"
          element={protect(<VendorBillDetailsPage />)}
        />
        <Route path="*" element={<Navigate to="/stock" replace />} />
      </Routes>
  );
}

export default function App() {
  return (
    <BrowserRouter>
      <AppRoutes />
    </BrowserRouter>
  );
}
