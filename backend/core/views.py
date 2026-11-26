from decimal import Decimal

from django.db.models import Q, Sum
from rest_framework import generics
from rest_framework.exceptions import PermissionDenied
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework_simplejwt.views import TokenObtainPairView, TokenRefreshView

from .branch_access import stock_queryset_for
from .models import Branch, Product
from .permissions import IsSuperAdmin
from .serializers import (
    BranchSerializer,
    OpticoTokenObtainPairSerializer,
    ProductSerializer,
    StockSerializer,
    UserSerializer,
)


class LoginView(TokenObtainPairView):
    serializer_class = OpticoTokenObtainPairSerializer
    permission_classes = [AllowAny]


class RefreshView(TokenRefreshView):
    permission_classes = [AllowAny]


class MeView(APIView):
    def get(self, request):
        return Response(UserSerializer(request.user).data)


class BranchListView(generics.ListAPIView):
    serializer_class = BranchSerializer

    def get_queryset(self):
        user = self.request.user
        queryset = Branch.objects.filter(is_active=True)
        if not user.can_view_all_branches:
            if not user.branch_id:
                raise PermissionDenied("Your account has no branch assignment.")
            queryset = queryset.filter(pk=user.branch_id)
        return queryset


class StockListView(generics.ListAPIView):
    serializer_class = StockSerializer

    def get_queryset(self):
        return stock_queryset_for(
            self.request.user, self.request.query_params.get("branch")
        )


class StockDetailView(generics.RetrieveAPIView):
    serializer_class = StockSerializer

    def get_queryset(self):
        # Detail access is always checked against the user's own branch;
        # a direct request for another branch's stock returns 404.
        return stock_queryset_for(self.request.user)


def product_queryset_for(user):
    """Shared catalog rows annotated with stock visible to the signed-in user."""
    if user.can_view_all_branches:
        return Product.objects.prefetch_related("variants").annotate(
            stock_total=Sum("stock__quantity_on_hand", default=0)
        )
    return Product.objects.prefetch_related("variants").annotate(
        stock_total=Sum(
            "stock__quantity_on_hand",
            filter=Q(stock__branch_id=user.branch_id),
            default=0,
        )
    )


def filter_products(queryset, params):
    query = (params.get("q") or "").strip()
    if query:
        queryset = queryset.filter(
            Q(name__icontains=query)
            | Q(sku__icontains=query)
            | Q(barcode__icontains=query)
            | Q(brand__icontains=query)
            | Q(variants__sku__icontains=query)
            | Q(variants__barcode__icontains=query)
        )

    category = (params.get("category") or "").strip()
    if category:
        queryset = queryset.filter(category__iexact=category)

    brand = (params.get("brand") or "").strip()
    if brand:
        queryset = queryset.filter(brand__iexact=brand)

    status_filter = (params.get("status") or "").strip().lower()
    if status_filter == "active":
        queryset = queryset.filter(is_active=True)
    elif status_filter == "inactive":
        queryset = queryset.filter(is_active=False)

    return queryset.distinct()


class ProductListView(generics.ListCreateAPIView):
    serializer_class = ProductSerializer

    def get_permissions(self):
        if self.request.method == "POST":
            return [IsAuthenticated(), IsSuperAdmin()]
        return [IsAuthenticated()]

    def get_queryset(self):
        return filter_products(
            product_queryset_for(self.request.user), self.request.query_params
        )


class ProductDetailView(generics.RetrieveUpdateAPIView):
    serializer_class = ProductSerializer

    def get_permissions(self):
        if self.request.method in ("PUT", "PATCH"):
            return [IsAuthenticated(), IsSuperAdmin()]
        return [IsAuthenticated()]

    def get_queryset(self):
        return product_queryset_for(self.request.user)


class ProductFacetsView(APIView):
    """Filter choices and catalog summary for the signed-in user's stock scope."""

    def get(self, request):
        queryset = product_queryset_for(request.user)
        categories = list(
            queryset.exclude(category="")
            .values_list("category", flat=True)
            .distinct()
            .order_by("category")
        )
        brands = list(
            queryset.exclude(brand="")
            .values_list("brand", flat=True)
            .distinct()
            .order_by("brand")
        )
        catalog_value = sum(
            (product.sell_price * product.stock_total for product in queryset),
            Decimal("0"),
        )
        return Response(
            {
                "categories": categories,
                "brands": brands,
                "stats": {
                    "total": queryset.count(),
                    "active": queryset.filter(is_active=True).count(),
                    "in_stock": queryset.filter(stock_total__gt=0).count(),
                    "catalog_value": str(catalog_value.quantize(Decimal("0.01"))),
                },
            }
        )
