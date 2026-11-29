from django.urls import path

from . import views

urlpatterns = [
    path("auth/login/", views.LoginView.as_view(), name="auth-login"),
    path("auth/refresh/", views.RefreshView.as_view(), name="auth-refresh"),
    path("auth/me/", views.MeView.as_view(), name="auth-me"),
    path("dashboard/", views.DashboardSummaryView.as_view(), name="dashboard-summary"),
    path("branches/", views.BranchListView.as_view(), name="branch-list"),
    path("branches/<int:pk>/", views.BranchDetailView.as_view(), name="branch-detail"),
    path("customers/", views.CustomerListView.as_view(), name="customer-list"),
    path(
        "customers/duplicate-check/",
        views.CustomerDuplicateCheckView.as_view(),
        name="customer-duplicate-check",
    ),
    path(
        "customers/<int:pk>/",
        views.CustomerDetailView.as_view(),
        name="customer-detail",
    ),
    path(
        "prescriptions/",
        views.PrescriptionListView.as_view(),
        name="prescription-list",
    ),
    path(
        "prescriptions/<int:pk>/",
        views.PrescriptionDetailView.as_view(),
        name="prescription-detail",
    ),
    path("pos/quote/", views.PosQuoteView.as_view(), name="pos-quote"),
    path(
        "pos/sales-executives/",
        views.PosSalesExecutiveListView.as_view(),
        name="pos-sales-executives",
    ),
    path("pos/finalize/", views.PosFinalizeView.as_view(), name="pos-finalize"),
    path(
        "pos/invoices/<int:pk>/",
        views.PosInvoiceDetailView.as_view(),
        name="pos-invoice-detail",
    ),
    path(
        "pos/invoices/<int:pk>/payments/",
        views.PosInvoicePaymentView.as_view(),
        name="pos-invoice-payment",
    ),
    path(
        "pos/invoices/<int:pk>/refunds/",
        views.PosInvoiceRefundView.as_view(),
        name="pos-invoice-refunds",
    ),
    path(
        "pos/invoices/<int:pk>/cancel/",
        views.PosInvoiceCancelView.as_view(),
        name="pos-invoice-cancel",
    ),
    path(
        "pos/invoices/<int:pk>/returns/",
        views.CustomerReturnListCreateView.as_view(),
        name="pos-invoice-return-create",
    ),
    path(
        "customer-returns/",
        views.CustomerReturnListCreateView.as_view(),
        name="customer-return-list",
    ),
    path(
        "customer-returns/<int:pk>/",
        views.CustomerReturnDetailView.as_view(),
        name="customer-return-detail",
    ),
    path("orders/", views.OrderListView.as_view(), name="order-list"),
    path("orders/<int:pk>/", views.OrderDetailView.as_view(), name="order-detail"),
    path(
        "orders/<int:pk>/status/",
        views.OrderStatusUpdateView.as_view(),
        name="order-status",
    ),
    path(
        "orders/<int:pk>/receive/",
        views.OrderReceiveView.as_view(),
        name="order-receive",
    ),
    path(
        "orders/<int:pk>/deliver/",
        views.OrderDeliverView.as_view(),
        name="order-deliver",
    ),
    path("stock/", views.StockListView.as_view(), name="stock-list"),
    path("stock/items/", views.StockItemLookupView.as_view(), name="stock-item-lookup"),
    path("stock/balance/", views.StockBalanceView.as_view(), name="stock-balance"),
    path(
        "stock/imports/template/",
        views.StockImportTemplateView.as_view(),
        name="stock-import-template",
    ),
    path(
        "stock/imports/preview/",
        views.StockImportPreviewView.as_view(),
        name="stock-import-preview",
    ),
    path(
        "stock/imports/confirm/",
        views.StockImportConfirmView.as_view(),
        name="stock-import-confirm",
    ),
    path("stock/entries/", views.StockEntryView.as_view(), name="stock-entry"),
    path(
        "stock/adjustments/",
        views.StockAdjustmentView.as_view(),
        name="stock-adjustment",
    ),
    path("stock/movements/", views.StockMovementHistoryView.as_view(), name="stock-movement-list"),
    path("stock/<int:pk>/", views.StockDetailView.as_view(), name="stock-detail"),
    path("transfers/", views.StockTransferListView.as_view(), name="transfer-list"),
    path(
        "transfers/<int:pk>/",
        views.StockTransferDetailView.as_view(),
        name="transfer-detail",
    ),
    path(
        "transfers/<int:pk>/approve/",
        views.StockTransferApproveView.as_view(),
        name="transfer-approve",
    ),
    path(
        "transfers/<int:pk>/dispatch/",
        views.StockTransferDispatchView.as_view(),
        name="transfer-dispatch",
    ),
    path(
        "transfers/<int:pk>/receive/",
        views.StockTransferReceiveView.as_view(),
        name="transfer-receive",
    ),
    path(
        "transfers/<int:pk>/cancel/",
        views.StockTransferCancelView.as_view(),
        name="transfer-cancel",
    ),
    path("products/", views.ProductListView.as_view(), name="product-list"),
    path("products/facets/", views.ProductFacetsView.as_view(), name="product-facets"),
    path(
        "products/<int:pk>/",
        views.ProductDetailView.as_view(),
        name="product-detail",
    ),
    path("suppliers/", views.SupplierListView.as_view(), name="supplier-list"),
    path(
        "vendor-bills/",
        views.VendorBillListCreateView.as_view(),
        name="vendor-bill-list",
    ),
    path(
        "vendor-bills/<int:pk>/",
        views.VendorBillDetailView.as_view(),
        name="vendor-bill-detail",
    ),
    path(
        "vendor-bills/<int:pk>/receive/",
        views.VendorBillReceiveView.as_view(),
        name="vendor-bill-receive",
    ),
    path(
        "vendor-bills/<int:pk>/payments/",
        views.VendorBillPaymentView.as_view(),
        name="vendor-bill-payment",
    ),
    path(
        "vendor-bills/<int:pk>/supplier-returns/",
        views.SupplierReturnListCreateView.as_view(),
        name="supplier-return-list",
    ),
    path(
        "vendor-bills/<int:pk>/supplier-returns/<int:return_pk>/credit/",
        views.SupplierReturnCreditView.as_view(),
        name="supplier-return-credit",
    ),
    path("promotions/", views.PromotionListCreateView.as_view(), name="promotion-list"),
    path(
        "promotions/<int:pk>/",
        views.PromotionDetailView.as_view(),
        name="promotion-detail",
    ),
    path(
        "pos/promotions/",
        views.PosEligiblePromotionsView.as_view(),
        name="pos-promotion-eligible",
    ),
    path("expenses/", views.DailyExpenseListCreateView.as_view(), name="expense-list"),
]
