import React from "react";
import { createRoot } from "react-dom/client";
import App from "./App";
import "./styles.css";
import "./catalog.css";
import "./stock.css";
import "./stockAdjustment.css";
import "./customer.css";
import "./pos.css";
import "./expenses.css";
import "./branch-management.css";
import "./transfer.css";
import "./excelImport.css";
import "./vendorPurchases.css";
import "./reportsDashboard.css";

createRoot(document.getElementById("root")).render(
  <React.StrictMode>
    <App />
  </React.StrictMode>,
);
