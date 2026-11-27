import { BrowserRouter, Navigate, Route, Routes } from "react-router-dom";
import { getToken } from "./auth";
import CatalogPage from "./pages/Catalog";
import CustomerDetailsPage from "./pages/CustomerDetails";
import CustomerFormPage from "./pages/CustomerForm";
import CustomersPage from "./pages/Customers";
import LoginPage from "./pages/Login";
import PrescriptionDetailsPage from "./pages/PrescriptionDetails";
import PrescriptionFormPage from "./pages/PrescriptionForm";
import ProductFormPage from "./pages/ProductForm";
import ProductDetailsPage from "./pages/ProductDetails";
import PosCheckoutPage from "./pages/PosCheckout";
import StockPage from "./pages/Stock";
import StockEntryPage from "./pages/StockEntry";
import StockHistoryPage from "./pages/StockHistory";

function ProtectedRoute({ children }) {
  if (!getToken()) {
    return <Navigate to="/login" replace />;
  }
  return children;
}

export default function App() {
  return (
    <BrowserRouter>
      <Routes>
        <Route
          path="/login"
          element={getToken() ? <Navigate to="/stock" replace /> : <LoginPage />}
        />
        <Route
          path="/pos"
          element={
            <ProtectedRoute>
              <PosCheckoutPage />
            </ProtectedRoute>
          }
        />
        <Route
          path="/stock"
          element={
            <ProtectedRoute>
              <StockPage />
            </ProtectedRoute>
          }
        />
        <Route
          path="/stock/add"
          element={
            <ProtectedRoute>
              <StockEntryPage />
            </ProtectedRoute>
          }
        />
        <Route
          path="/stock/history"
          element={
            <ProtectedRoute>
              <StockHistoryPage />
            </ProtectedRoute>
          }
        />
        <Route
          path="/catalog"
          element={
            <ProtectedRoute>
              <CatalogPage />
            </ProtectedRoute>
          }
        />
        <Route
          path="/catalog/new"
          element={
            <ProtectedRoute>
              <ProductFormPage />
            </ProtectedRoute>
          }
        />
        <Route
          path="/catalog/:id"
          element={
            <ProtectedRoute>
              <ProductDetailsPage />
            </ProtectedRoute>
          }
        />
        <Route
          path="/catalog/:id/edit"
          element={
            <ProtectedRoute>
              <ProductFormPage />
            </ProtectedRoute>
          }
        />
        <Route
          path="/customers"
          element={
            <ProtectedRoute>
              <CustomersPage />
            </ProtectedRoute>
          }
        />
        <Route
          path="/customers/new"
          element={
            <ProtectedRoute>
              <CustomerFormPage />
            </ProtectedRoute>
          }
        />
        <Route
          path="/customers/:id"
          element={
            <ProtectedRoute>
              <CustomerDetailsPage />
            </ProtectedRoute>
          }
        />
        <Route
          path="/customers/:id/edit"
          element={
            <ProtectedRoute>
              <CustomerFormPage />
            </ProtectedRoute>
          }
        />
        <Route
          path="/customers/:customerId/prescriptions/new"
          element={
            <ProtectedRoute>
              <PrescriptionFormPage />
            </ProtectedRoute>
          }
        />
        <Route
          path="/prescriptions/:id"
          element={
            <ProtectedRoute>
              <PrescriptionDetailsPage />
            </ProtectedRoute>
          }
        />
        <Route
          path="/customers/:customerId/prescriptions/:prescriptionId/correct"
          element={
            <ProtectedRoute>
              <PrescriptionFormPage />
            </ProtectedRoute>
          }
        />
        <Route path="*" element={<Navigate to="/stock" replace />} />
      </Routes>
    </BrowserRouter>
  );
}
