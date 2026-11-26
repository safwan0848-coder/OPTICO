import { BrowserRouter, Navigate, Route, Routes } from "react-router-dom";
import { getToken } from "./auth";
import CatalogPage from "./pages/Catalog";
import LoginPage from "./pages/Login";
import ProductFormPage from "./pages/ProductForm";
import ProductDetailsPage from "./pages/ProductDetails";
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
        <Route path="*" element={<Navigate to="/stock" replace />} />
      </Routes>
    </BrowserRouter>
  );
}
