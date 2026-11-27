from django.urls import path

from . import views

urlpatterns = [
    path("auth/login/", views.LoginView.as_view(), name="auth-login"),
    path("auth/refresh/", views.RefreshView.as_view(), name="auth-refresh"),
    path("auth/me/", views.MeView.as_view(), name="auth-me"),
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
    path("stock/entries/", views.StockEntryView.as_view(), name="stock-entry"),
    path("stock/movements/", views.StockMovementHistoryView.as_view(), name="stock-movement-list"),
    path("stock/<int:pk>/", views.StockDetailView.as_view(), name="stock-detail"),
    path("products/", views.ProductListView.as_view(), name="product-list"),
    path("products/facets/", views.ProductFacetsView.as_view(), name="product-facets"),
    path(
        "products/<int:pk>/",
        views.ProductDetailView.as_view(),
        name="product-detail",
    ),
]
