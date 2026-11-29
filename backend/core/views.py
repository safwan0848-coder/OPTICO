from decimal import Decimal

from datetime import date

from django.db.models import Q, Sum
from django.http import HttpResponse
from rest_framework import generics, serializers, status
from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework_simplejwt.views import TokenObtainPairView, TokenRefreshView

from .branch_access import (
    resolve_branch_filter,
    resolve_invoice_branch_for_write,
    resolve_stock_branch_for_write,
    stock_queryset_for,
)
from .dashboard_service import build_dashboard_summary, resolve_period
from .models import (
    Branch,
    BranchStock,
    Customer,
    CustomerReturn,
    DailyExpense,
    ENTRY_TYPE_CHOICES,
    InvoiceCancellation,
    ORDER_DELIVERED,
    ORDER_RECEIVED,
    ORDER_STATUS_CHOICES,
    STOCK_ENTRY_TYPE_CHOICES,
    TRANSFER_STATUS_CHOICES,
    Order,
    Prescription,
    Product,
    ProductVariant,
    PosInvoice,
    PosRefund,
    PosRefundBatch,
    Promotion,
    StockMovement,
    StockTransfer,
    Supplier,
    SupplierReturnBatch,
    VendorBill,
    User,
    normalize_phone_number,
)
from .promotion_service import (
    eligible_promotions,
    serialize_eligible_promotion,
)
from .permissions import (
    CanManageCustomers,
    CanManageInvoiceReversals,
    CanManageTransfers,
    CanPostStockEntry,
    CanReadPrescriptions,
    CanRecordPrescriptions,
    CanViewFinancialReports,
    IsSuperAdmin,
)
from .serializers import (
    BranchSerializer,
    CustomerDuplicateCheckSerializer,
    CustomerReturnSerializer,
    CustomerReturnWriteSerializer,
    CustomerSerializer,
    DailyExpenseSerializer,
    DailyExpenseWriteSerializer,
    PositiveWholeNumberField,
    PrescriptionSerializer,
    StockImportBatchSerializer,
    StockImportConfirmSerializer,
    StockImportPreviewSerializer,
    customer_match_summary,
    ProductVariantSerializer,
    ProductSerializer,
    PromotionSerializer,
    PromotionWriteSerializer,
    OpticoTokenObtainPairSerializer,
    OrderActionSerializer,
    OrderSerializer,
    PosQuoteSerializer,
    PosFinalizeSerializer,
    PosBalanceCollectionSerializer,
    PosInvoiceCancelSerializer,
    PosRefundCreateSerializer,
    StockTransferActionSerializer,
    StockTransferCreateSerializer,
    StockTransferSerializer,
    available_stock_quantity,
    current_stock_quantity,
    stock_is_established,
    validate_stock_item,
    StockAdjustmentSerializer,
    StockEntrySerializer,
    StockMovementSerializer,
    StockSerializer,
    SupplierReturnCreateSerializer,
    SupplierReturnCreditCreateSerializer,
    SupplierReturnCreditSerializer,
    SupplierReturnSerializer,
    SupplierSerializer,
    VendorBillCreateSerializer,
    VendorBillPaymentCreateSerializer,
    VendorBillPaymentSerializer,
    VendorBillReceiveSerializer,
    VendorBillSerializer,
    UserSerializer,
)
from .excel_import_service import build_template
from .order_service import deliver_order, transition_order
from .refund_service import (
    cancel_invoice,
    post_refund,
    refund_pending_payload,
    serialize_cancellation,
    serialize_refund_batch,
)
from .return_service import create_customer_return
from .transfer_service import (
    approve_transfer,
    cancel_transfer,
    create_transfer,
    dispatch_transfer,
    receive_transfer,
)
from .pos_sales import (
    collect_invoice_balance,
    finalize_sale,
    invoice_payload,
)


class LoginView(TokenObtainPairView):
    serializer_class = OpticoTokenObtainPairSerializer
    permission_classes = [AllowAny]


class RefreshView(TokenRefreshView):
    permission_classes = [AllowAny]


class MeView(APIView):
    def get(self, request):
        return Response(UserSerializer(request.user).data)


class DashboardSummaryView(APIView):
    """Read-only, branch-scoped totals and operational dashboard cards."""

    permission_classes = [IsAuthenticated, CanViewFinancialReports]

    def get(self, request):
        return Response(build_dashboard_summary(request.user, request.query_params))


def _scoped_promotion_queryset(user, raw_branch):
    scope, branch_id = resolve_branch_filter(user, raw_branch)
    queryset = Promotion.objects.select_related("branch").prefetch_related(
        "items__product", "items__variant"
    )
    if scope == "single":
        queryset = queryset.filter(Q(branch__isnull=True) | Q(branch_id=branch_id))
    return queryset


class PromotionListCreateView(generics.ListCreateAPIView):
    """Dated item discounts; managers write their own branch only."""

    def get_permissions(self):
        if self.request.method == "POST":
            return [IsAuthenticated(), CanPostStockEntry()]
        return [IsAuthenticated()]

    def get_serializer_class(self):
        if self.request.method == "POST":
            return PromotionWriteSerializer
        return PromotionSerializer

    def get_queryset(self):
        queryset = _scoped_promotion_queryset(
            self.request.user, self.request.query_params.get("branch")
        )
        params = self.request.query_params
        active = (params.get("active") or "").strip().lower()
        if active in {"true", "1"}:
            queryset = queryset.filter(is_active=True)
        elif active in {"false", "0"}:
            queryset = queryset.filter(is_active=False)
        for field, lookup in (("start", "end_date__gte"), ("end", "start_date__lte")):
            raw = (params.get(field) or "").strip()
            if raw:
                try:
                    value = date.fromisoformat(raw)
                except ValueError as exc:
                    raise ValidationError(
                        {field: "Dates must use YYYY-MM-DD format."}
                    ) from exc
                queryset = queryset.filter(**{lookup: value})
        return queryset.order_by("-start_date", "-id")

    def create(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data, context={"request": request})
        serializer.is_valid(raise_exception=True)
        promotion = serializer.save()
        return Response(
            PromotionSerializer(promotion).data,
            status=(
                status.HTTP_200_OK
                if getattr(promotion, "_replayed", False)
                else status.HTTP_201_CREATED
            ),
        )


class PromotionDetailView(generics.RetrieveUpdateAPIView):
    def get_permissions(self):
        if self.request.method in {"PATCH", "PUT"}:
            return [IsAuthenticated(), CanPostStockEntry()]
        return [IsAuthenticated()]

    def get_serializer_class(self):
        if self.request.method in {"PATCH", "PUT"}:
            return PromotionWriteSerializer
        return PromotionSerializer

    def get_queryset(self):
        return _scoped_promotion_queryset(
            self.request.user, self.request.query_params.get("branch")
        )

    def perform_update(self, serializer):
        user = self.request.user
        instance = serializer.instance
        if not user.can_view_all_branches and (
            instance.branch_id is None or instance.branch_id != user.branch_id
        ):
            raise PermissionDenied(
                "You may only edit promotions owned by your assigned branch."
            )
        serializer.save()

    def update(self, request, *args, **kwargs):
        instance = self.get_object()
        serializer = self.get_serializer(
            instance, data=request.data, partial=True, context={"request": request}
        )
        serializer.is_valid(raise_exception=True)
        self.perform_update(serializer)
        return Response(PromotionSerializer(serializer.instance).data)


class PosEligiblePromotionsView(APIView):
    """All dated offers currently available at the resolved selling branch."""

    permission_classes = [IsAuthenticated]

    def get(self, request):
        branch = resolve_stock_branch_for_write(
            request.user, request.query_params.get("branch")
        )
        raw_as_of = (request.query_params.get("as_of") or "").strip()
        as_of = None
        if raw_as_of:
            try:
                as_of = date.fromisoformat(raw_as_of)
            except ValueError as exc:
                raise ValidationError(
                    {"as_of": "Dates must use YYYY-MM-DD format."}
                ) from exc
        return Response(
            [
                serialize_eligible_promotion(promotion)
                for promotion in eligible_promotions(branch, as_of=as_of)
            ]
        )


class DailyExpenseListCreateView(APIView):
    """Branch-scoped expense ledger with manager-only writes."""

    def get_permissions(self):
        if self.request.method == "POST":
            return [IsAuthenticated(), CanPostStockEntry()]
        return [IsAuthenticated()]

    def get(self, request):
        params = request.query_params
        period = resolve_period(params)
        scope, branch_id = resolve_branch_filter(
            request.user, params.get("branch")
        )
        queryset = DailyExpense.objects.select_related("branch", "recorded_by").filter(
            expense_date__gte=period["start_date"],
            expense_date__lte=period["end_date"],
        )
        if branch_id:
            queryset = queryset.filter(branch_id=branch_id)
        category = (params.get("category") or "").strip()
        if category:
            queryset = queryset.filter(category=category)
        total = queryset.aggregate(total=Sum("amount"))["total"] or Decimal("0.00")
        selected_branch = Branch.objects.filter(pk=branch_id).first() if branch_id else None
        return Response(
            {
                "period": {
                    "preset": period["preset"],
                    "start_date": period["start_date"].isoformat(),
                    "end_date": period["end_date"].isoformat(),
                },
                "scope": {
                    "scope": scope,
                    "branch": (
                        None
                        if selected_branch is None
                        else {
                            "id": selected_branch.pk,
                            "code": selected_branch.code,
                            "name": selected_branch.name,
                        }
                    ),
                },
                "totals": {
                    "count": queryset.count(),
                    "amount": str(total.quantize(Decimal("0.01"))),
                    "basis": "expense_date",
                },
                "results": DailyExpenseSerializer(queryset, many=True).data,
            }
        )

    def post(self, request):
        serializer = DailyExpenseWriteSerializer(
            data=request.data, context={"request": request}
        )
        serializer.is_valid(raise_exception=True)
        expense = serializer.save()
        return Response(
            DailyExpenseSerializer(expense).data,
            status=(
                status.HTTP_200_OK
                if getattr(expense, "_replayed", False)
                else status.HTTP_201_CREATED
            ),
        )


class BranchListView(generics.ListCreateAPIView):
    serializer_class = BranchSerializer

    def get_permissions(self):
        if self.request.method == "POST":
            return [IsAuthenticated(), IsSuperAdmin()]
        return [IsAuthenticated()]

    def get_queryset(self):
        user = self.request.user
        queryset = Branch.objects.filter(is_active=True)
        if user.can_view_all_branches and self.request.query_params.get(
            "include_inactive"
        ) == "true":
            queryset = Branch.objects.all()
        if not user.can_view_all_branches:
            if not user.branch_id:
                raise PermissionDenied("Your account has no branch assignment.")
            queryset = queryset.filter(pk=user.branch_id)
        return queryset


class BranchDetailView(generics.RetrieveUpdateAPIView):
    serializer_class = BranchSerializer
    queryset = Branch.objects.all()

    def get_permissions(self):
        if self.request.method in ("PUT", "PATCH"):
            return [IsAuthenticated(), IsSuperAdmin()]
        return [IsAuthenticated()]

    def get_queryset(self):
        user = self.request.user
        queryset = Branch.objects.all()
        if not user.can_view_all_branches:
            if not user.branch_id:
                raise PermissionDenied("Your account has no branch assignment.")
            queryset = queryset.filter(pk=user.branch_id, is_active=True)
        return queryset


def customer_queryset():
    return Customer.objects.select_related(
        "originating_branch", "created_by", "updated_by"
    )


def filter_customers(queryset, params):
    query = (params.get("q") or "").strip()
    if not query:
        return queryset
    condition = Q(name__icontains=query)
    digits = normalize_phone_number(query)
    if digits:
        condition |= Q(phone__icontains=digits)
    return queryset.filter(condition)


def prescription_queryset_for(user):
    """Scope optical records to the caller's explicitly granted branch access."""
    scope, branch_id = resolve_branch_filter(user, None)
    queryset = Prescription.objects.select_related(
        "customer", "branch", "created_by", "supersedes"
    )
    if scope == "single":
        queryset = queryset.filter(branch_id=branch_id)
    return queryset


class PrescriptionListView(generics.ListCreateAPIView):
    """Dedicated optical history list/create endpoint.

    Optical values are intentionally not embedded in customer responses; the
    profile fetches this endpoint separately after authorization.
    """

    serializer_class = PrescriptionSerializer

    def get_permissions(self):
        if self.request.method == "POST":
            return [IsAuthenticated(), CanRecordPrescriptions()]
        return [IsAuthenticated(), CanReadPrescriptions()]

    def get_queryset(self):
        queryset = prescription_queryset_for(self.request.user)

        customer_id = self.request.query_params.get("customer")
        if customer_id:
            if customer_id.isdigit():
                queryset = queryset.filter(customer_id=int(customer_id))
            else:
                queryset = queryset.none()

        raw_branch = self.request.query_params.get("branch")
        if raw_branch is not None:
            scope, branch_id = resolve_branch_filter(self.request.user, raw_branch)
            if scope == "single":
                queryset = queryset.filter(branch_id=branch_id)

        return queryset.order_by("-prescription_date", "-id")


class PrescriptionDetailView(generics.RetrieveAPIView):
    serializer_class = PrescriptionSerializer
    permission_classes = [IsAuthenticated, CanReadPrescriptions]

    def get_queryset(self):
        return prescription_queryset_for(self.request.user)


class CustomerListView(generics.ListCreateAPIView):
    serializer_class = CustomerSerializer

    def get_permissions(self):
        if self.request.method == "POST":
            return [IsAuthenticated(), CanManageCustomers()]
        return [IsAuthenticated()]

    def get_queryset(self):
        return filter_customers(
            customer_queryset(), self.request.query_params
        ).order_by("name", "id")

    def perform_create(self, serializer):
        serializer.save()


class CustomerDetailView(generics.RetrieveUpdateAPIView):
    serializer_class = CustomerSerializer

    def get_queryset(self):
        return customer_queryset()

    def get_permissions(self):
        if self.request.method in ("PUT", "PATCH"):
            return [IsAuthenticated(), CanManageCustomers()]
        return [IsAuthenticated()]


class CustomerDuplicateCheckView(APIView):
    """Return exact and ambiguous matches before registering a customer."""

    def post(self, request):
        serializer = CustomerDuplicateCheckSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        name = (serializer.validated_data.get("name") or "").strip()
        phone = serializer.validated_data.get("phone") or ""
        return Response(self._matches(name, phone))

    def get(self, request):
        serializer = CustomerDuplicateCheckSerializer(data=request.query_params)
        serializer.is_valid(raise_exception=True)
        name = (serializer.validated_data.get("name") or "").strip()
        phone = serializer.validated_data.get("phone") or ""
        return Response(self._matches(name, phone))

    def _matches(self, name, phone):
        exact = []
        if phone:
            exact = [
                customer_match_summary(customer)
                for customer in customer_queryset().filter(phone=phone)
            ]

        possible = []
        if name:
            possible = list(
                customer_queryset().filter(name__icontains=name)[:10]
            )
        elif phone and len(phone) >= 4:
            possible = list(
                customer_queryset().filter(phone__endswith=phone[-4:])[:10]
            )
        exact_ids = {item["id"] for item in exact}
        possible_matches = [
            customer_match_summary(customer)
            for customer in possible
            if customer.pk not in exact_ids
        ]
        return {
            "exact_matches": exact,
            "possible_matches": possible_matches,
            "requires_review": bool(exact or possible_matches),
        }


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


def parse_positive_id(value, field):
    if value in (None, ""):
        return None
    text = str(value).strip()
    if not text.isdigit() or int(text) <= 0:
        raise ValidationError({field: "Provide a positive whole-number ID."})
    return int(text)


def product_summary(product, request=None):
    image_url = ""
    if product.image:
        image_url = product.image.url
        if request is not None:
            image_url = request.build_absolute_uri(image_url)
    return {
        "id": product.pk,
        "sku": product.sku,
        "barcode": product.barcode,
        "name": product.name,
        "category": product.category,
        "brand": product.brand,
        "image": image_url,
    }


def variant_summary(variant, current_quantity=0):
    return {
        "id": variant.pk,
        "sku": variant.sku,
        "barcode": variant.barcode,
        "name": variant.name,
        "attributes": variant.attributes,
        "is_active": variant.is_active,
        "current_quantity": current_quantity,
    }


class StockItemLookupView(APIView):
    """Catalog search augmented with balances for one authorized branch."""

    def get(self, request):
        branch = resolve_stock_branch_for_write(
            request.user, request.query_params.get("branch")
        )
        query = (request.query_params.get("q") or "").strip()
        if not query:
            return Response(
                {
                    "branch": BranchSerializer(branch).data,
                    "query": query,
                    "products": [],
                    "message": "Enter a product name, SKU, or barcode to search.",
                }
            )

        products = list(
            filter_products(
                Product.objects.filter(is_active=True).prefetch_related("variants"),
                request.query_params,
            )[:20]
        )
        stock_rows = list(
            BranchStock.objects.filter(branch=branch, product__in=products)
        )
        legacy_rows = {
            row.product_id: row for row in stock_rows if row.variant_id is None
        }
        variant_rows = {
            row.variant_id: row for row in stock_rows if row.variant_id is not None
        }

        results = []
        for product in products:
            has_variants = product.variants.exists()
            product_rows = [
                row for row in stock_rows if row.product_id == product.pk
            ]
            item = {
                **product_summary(product, request),
                "has_variants": has_variants,
                "stock_on_hand": sum(row.quantity_on_hand for row in product_rows),
                "variants": [],
                "product_item": None,
                "legacy_stock": None,
            }
            legacy = legacy_rows.get(product.pk)
            if legacy is not None:
                item["legacy_stock"] = {
                    "stock_id": legacy.pk,
                    "quantity_on_hand": legacy.quantity_on_hand,
                    "quantity_reserved": legacy.quantity_reserved,
                    "current_quantity": legacy.quantity_available,
                    "selectable": not has_variants,
                    "note": (
                        "Unassigned product-level stock; not selectable for a variant."
                        if has_variants
                        else ""
                    ),
                }
            if has_variants:
                item["variants"] = [
                    {
                        **variant_summary(
                            variant,
                            variant_rows.get(variant.pk).quantity_available
                            if variant.pk in variant_rows
                            else 0,
                        ),
                        "selectable": variant.is_active,
                    }
                    for variant in product.variants.all()
                ]
            else:
                item["product_item"] = {
                    "variant": None,
                    "current_quantity": (
                        legacy.quantity_available if legacy is not None else 0
                    ),
                }
            results.append(item)

        return Response(
            {
                "branch": BranchSerializer(branch).data,
                "query": query,
                "products": results,
            }
        )


class StockBalanceView(APIView):
    """Current and proposed balance for one exact branch item."""

    def get(self, request):
        branch = resolve_stock_branch_for_write(
            request.user, request.query_params.get("branch")
        )
        product_id = parse_positive_id(request.query_params.get("product"), "product")
        if product_id is None:
            raise ValidationError({"product": "Select a product."})
        product = Product.objects.filter(pk=product_id).first()
        if product is None:
            raise ValidationError({"product": "Product not found."})

        variant_id = parse_positive_id(request.query_params.get("variant"), "variant")
        variant = (
            ProductVariant.objects.filter(pk=variant_id).first()
            if variant_id is not None
            else None
        )
        if variant_id is not None and variant is None:
            raise ValidationError({"variant": "Variant not found."})
        variant = validate_stock_item(product, variant)

        raw_quantity = request.query_params.get("quantity")
        if raw_quantity in (None, ""):
            quantity = 1
        else:
            quantity = PositiveWholeNumberField(min_value=1).to_internal_value(
                raw_quantity
            )
        current = current_stock_quantity(branch, product, variant)
        return Response(
            {
                "branch": BranchSerializer(branch).data,
                "product": product_summary(product, request),
                "variant": (
                    ProductVariantSerializer(variant).data if variant else None
                ),
                "entry_types": [
                    {"value": value, "label": label}
                    for value, label in STOCK_ENTRY_TYPE_CHOICES
                ],
                "current_quantity": current,
                "quantity_on_hand": current,
                "quantity_reserved": (
                    BranchStock.objects.filter(
                        branch=branch, product=product, variant=variant
                    )
                    .values_list("quantity_reserved", flat=True)
                    .first()
                    or 0
                ),
                "quantity_available": available_stock_quantity(
                    branch, product, variant
                ),
                "quantity": quantity,
                "proposed_balance": current + quantity,
                "opening_stock_allowed": not stock_is_established(
                    branch, product, variant
                ),
            }
        )


class PosQuoteView(APIView):
    """Read-only checkout pricing and availability check."""

    permission_classes = [IsAuthenticated]

    def post(self, request):
        serializer = PosQuoteSerializer(
            data=request.data, context={"request": request}
        )
        serializer.is_valid(raise_exception=True)
        return Response(serializer.validated_data["quote"])


class PosSalesExecutiveListView(APIView):
    """List active sales staff assigned to the resolved selling branch."""

    permission_classes = [IsAuthenticated]

    def get(self, request):
        branch = resolve_stock_branch_for_write(
            request.user, request.query_params.get("branch")
        )
        people = User.objects.filter(
            branch=branch, is_active=True, role__in=["staff", "manager"]
        ).order_by("full_name", "id")
        return Response(
            [
                {"id": person.pk, "name": person.full_name, "email": person.email}
                for person in people
            ]
        )


class PosFinalizeView(APIView):
    """Finalize one full-paid sale as a single database transaction."""

    permission_classes = [IsAuthenticated]

    def post(self, request):
        serializer = PosFinalizeSerializer(
            data=request.data, context={"request": request}
        )
        serializer.is_valid(raise_exception=True)
        invoice, replayed = finalize_sale(
            serializer.validated_data, request.user
        )
        invoice = PosInvoice.objects.select_related(
            "branch", "customer", "sales_executive", "operator"
        ).prefetch_related(
            "lines__order_line__order", "lines__customer_returns", "payments"
        ).get(pk=invoice.pk)
        payload = invoice_payload(invoice, replayed=replayed)
        return Response(
            payload,
            status=(
                status.HTTP_200_OK if replayed else status.HTTP_201_CREATED
            ),
        )


class PosInvoiceDetailView(APIView):
    """Branch-scoped read path for refreshing a finalized invoice."""

    permission_classes = [IsAuthenticated]

    def get(self, request, pk):
        branch = resolve_stock_branch_for_write(
            request.user, request.query_params.get("branch")
        )
        invoice = (
            PosInvoice.objects.select_related(
                "branch", "customer", "sales_executive", "operator"
            )
            .prefetch_related(
            "lines__order_line__order", "lines__customer_returns", "payments"
        )
            .filter(pk=pk, branch=branch)
            .first()
        )
        if invoice is None:
            from rest_framework.exceptions import NotFound

            raise NotFound("Invoice not found.")
        return Response(invoice_payload(invoice))


class PosInvoicePaymentView(APIView):
    """Collect one or more balance tenders on an existing invoice."""

    permission_classes = [IsAuthenticated]

    def post(self, request, pk):
        serializer = PosBalanceCollectionSerializer(
            data=request.data, context={"request": request}
        )
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        invoice, replayed = collect_invoice_balance(
            pk, data["branch"], data, request.user
        )
        invoice = (
            PosInvoice.objects.select_related(
                "branch", "customer", "sales_executive", "operator"
            )
            .prefetch_related(
            "lines__order_line__order", "lines__customer_returns", "payments"
        )
            .get(pk=invoice.pk)
        )
        return Response(
            invoice_payload(invoice, replayed=replayed),
            status=status.HTTP_200_OK if replayed else status.HTTP_201_CREATED,
        )


def _invoice_for_reversal(invoice_id):
    return (
        PosInvoice.objects.select_related(
            "branch", "customer", "sales_executive", "operator"
        )
        .prefetch_related(
            "lines__order_line__order",
            "lines__customer_returns",
            "payments",
            "refund_batches__refunds",
        )
        .filter(pk=invoice_id)
        .first()
    )


def _require_invoice(invoice_id):
    invoice = _invoice_for_reversal(invoice_id)
    if invoice is None:
        raise NotFound("Invoice not found.")
    return invoice


class PosInvoiceRefundView(APIView):
    """Post or inspect auditable money refunds against one invoice."""

    def get_permissions(self):
        if self.request.method == "POST":
            return [IsAuthenticated(), CanManageInvoiceReversals()]
        return [IsAuthenticated()]

    def get(self, request, pk):
        invoice = _require_invoice(pk)
        resolve_invoice_branch_for_write(
            request.user, invoice, request.query_params.get("branch")
        )
        batches = (
            PosRefundBatch.objects.filter(invoice=invoice)
            .select_related("cancellation")
            .prefetch_related("refunds")
            .order_by("-refunded_at", "-id")
        )
        serialized = [serialize_refund_batch(batch) for batch in batches]
        return Response(
            {
                "invoice": invoice.pk,
                "refunds": serialized,
                "refunded_amount": str(
                    sum((Decimal(row["amount"]) for row in serialized), Decimal("0.00"))
                ),
                **refund_pending_payload(invoice),
            }
        )

    def post(self, request, pk):
        invoice = _require_invoice(pk)
        serializer = PosRefundCreateSerializer(
            data=request.data, context={"request": request, "invoice": invoice}
        )
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        invoice, batch, replayed = post_refund(
            pk, data["branch"], data, request.user
        )
        invoice = _require_invoice(invoice.pk)
        response = invoice_payload(invoice, replayed=replayed)
        response["refund"] = serialize_refund_batch(batch)
        return Response(
            response,
            status=status.HTTP_200_OK if replayed else status.HTTP_201_CREATED,
        )


class PosInvoiceCancelView(APIView):
    """Inspect or post an authoritative invoice cancellation/reversal."""

    def get_permissions(self):
        if self.request.method == "POST":
            return [IsAuthenticated(), CanManageInvoiceReversals()]
        return [IsAuthenticated()]

    def get(self, request, pk):
        invoice = _require_invoice(pk)
        resolve_invoice_branch_for_write(
            request.user, invoice, request.query_params.get("branch")
        )
        cancellation = (
            serialize_cancellation(invoice.cancellation)
            if hasattr(invoice, "cancellation")
            else None
        )
        return Response(
            {
                "invoice": invoice.pk,
                "status": invoice.status,
                "is_cancelled": invoice.status == PosInvoice.STATUS_CANCELLED,
                "cancellation": cancellation,
                **refund_pending_payload(invoice),
            }
        )

    def post(self, request, pk):
        invoice = _require_invoice(pk)
        serializer = PosInvoiceCancelSerializer(
            data=request.data, context={"request": request, "invoice": invoice}
        )
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        invoice, cancellation, replayed = cancel_invoice(
            pk, data["branch"], data, request.user
        )
        invoice = _require_invoice(invoice.pk)
        response = invoice_payload(invoice, replayed=replayed)
        response["cancellation_record"] = serialize_cancellation(cancellation)
        return Response(
            response,
            status=status.HTTP_200_OK if replayed else status.HTTP_201_CREATED,
        )


def order_queryset_for(user, raw_branch=None):
    """Scope fulfillment reads to the caller's assigned or selected branch."""
    scope, branch_id = resolve_branch_filter(user, raw_branch)
    queryset = Order.objects.select_related(
        "branch",
        "invoice",
        "customer",
        "sales_executive",
        "created_by",
    ).prefetch_related(
        "lines__product",
        "lines__variant",
        "lines__prescription",
        "lines__sourcing",
        "events__actor",
    )
    if scope == "single":
        queryset = queryset.filter(branch_id=branch_id)
    return queryset


class OrderListView(generics.ListAPIView):
    """Branch-scoped pending order queue."""

    serializer_class = OrderSerializer
    permission_classes = [IsAuthenticated]

    def get_queryset(self):
        params = self.request.query_params
        queryset = order_queryset_for(self.request.user, params.get("branch"))
        status_value = (params.get("status") or "").strip()
        if status_value:
            if status_value not in dict(ORDER_STATUS_CHOICES):
                raise ValidationError({"status": "Unknown order status."})
            queryset = queryset.filter(status=status_value)
        elif params.get("include_delivered") != "true":
            queryset = queryset.exclude(status=ORDER_DELIVERED)

        customer_id = parse_positive_id(params.get("customer"), "customer")
        if customer_id is not None:
            queryset = queryset.filter(customer_id=customer_id)
        invoice_id = parse_positive_id(params.get("invoice"), "invoice")
        if invoice_id is not None:
            queryset = queryset.filter(invoice_id=invoice_id)
        return queryset.order_by("-requested_at", "-id")


class OrderDetailView(generics.RetrieveAPIView):
    serializer_class = OrderSerializer
    permission_classes = [IsAuthenticated]

    def get_queryset(self):
        return order_queryset_for(self.request.user)


class OrderStatusUpdateView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request, pk):
        serializer = OrderActionSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        if not data.get("status"):
            raise ValidationError({"status": "Select the next order status."})
        branch = resolve_stock_branch_for_write(request.user, data.get("branch"))
        order, replayed = transition_order(
            pk, branch, data["status"], data, request.user
        )
        payload = dict(OrderSerializer(order, context={"request": request}).data)
        payload["replayed"] = replayed
        return Response(
            payload,
            status=status.HTTP_200_OK if replayed else status.HTTP_201_CREATED,
        )


class OrderReceiveView(APIView):
    """Post sourced stock once and move the order to Received."""

    permission_classes = [IsAuthenticated, CanPostStockEntry]

    def post(self, request, pk):
        serializer = OrderActionSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        branch = resolve_stock_branch_for_write(request.user, data.get("branch"))
        order, replayed = transition_order(
            pk, branch, ORDER_RECEIVED, data, request.user
        )
        payload = dict(OrderSerializer(order, context={"request": request}).data)
        payload["replayed"] = replayed
        return Response(
            payload,
            status=status.HTTP_200_OK if replayed else status.HTTP_201_CREATED,
        )


class OrderDeliverView(APIView):
    """Collect any invoice balance through POS, then record final delivery."""

    permission_classes = [IsAuthenticated]

    def post(self, request, pk):
        serializer = OrderActionSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        branch = resolve_stock_branch_for_write(request.user, data.get("branch"))
        order, replayed = deliver_order(pk, branch, data, request.user)
        invoice = PosInvoice.objects.select_related(
            "branch", "customer", "sales_executive", "operator"
        ).prefetch_related(
            "lines__order_line__order", "lines__customer_returns", "payments"
        ).get(pk=order.invoice_id)
        payload = dict(OrderSerializer(order, context={"request": request}).data)
        payload["invoice"] = invoice_payload(invoice, replayed=replayed)
        payload["replayed"] = replayed
        return Response(
            payload,
            status=status.HTTP_200_OK if replayed else status.HTTP_201_CREATED,
        )


class StockEntryView(APIView):
    permission_classes = [IsAuthenticated, CanPostStockEntry]

    def post(self, request):
        serializer = StockEntrySerializer(
            data=request.data, context={"request": request}
        )
        serializer.is_valid(raise_exception=True)
        movement, replayed = serializer.save()
        payload = dict(
            StockMovementSerializer(movement, context={"request": request}).data
        )
        payload["replayed"] = replayed
        return Response(
            payload,
            status=(
                status.HTTP_200_OK if replayed else status.HTTP_201_CREATED
            ),
        )


class StockImportTemplateView(APIView):
    """Download the opening-stock workbook for one authorized active branch."""

    permission_classes = [IsAuthenticated, CanPostStockEntry]

    def get(self, request):
        branch = resolve_stock_branch_for_write(
            request.user, request.query_params.get("branch")
        )
        response = HttpResponse(
            build_template(branch).getvalue(),
            content_type=(
                "application/vnd.openxmlformats-officedocument."
                "spreadsheetml.sheet"
            ),
        )
        response["Content-Disposition"] = (
            f'attachment; filename="opening-stock-{branch.code}.xlsx"'
        )
        return response


class StockImportPreviewView(APIView):
    """Validate an uploaded workbook and return a read-only preview."""

    permission_classes = [IsAuthenticated, CanPostStockEntry]

    def post(self, request):
        serializer = StockImportPreviewSerializer(
            data=request.data, context={"request": request}
        )
        serializer.is_valid(raise_exception=True)
        return Response(serializer.validated_data["preview"])


class StockImportConfirmView(APIView):
    """Atomically post a revalidated opening-stock import batch."""

    permission_classes = [IsAuthenticated, CanPostStockEntry]

    def post(self, request):
        serializer = StockImportConfirmSerializer(
            data=request.data, context={"request": request}
        )
        serializer.is_valid(raise_exception=True)
        batch, replayed = serializer.save()
        payload = dict(
            StockImportBatchSerializer(batch, context={"request": request}).data
        )
        payload["replayed"] = replayed
        return Response(
            payload,
            status=(
                status.HTTP_200_OK if replayed else status.HTTP_201_CREATED
            ),
        )


class StockAdjustmentView(APIView):
    """Post a signed stock adjustment using the existing stock-write policy."""

    permission_classes = [IsAuthenticated, CanPostStockEntry]

    def post(self, request):
        serializer = StockAdjustmentSerializer(
            data=request.data, context={"request": request}
        )
        serializer.is_valid(raise_exception=True)
        movement, replayed = serializer.save()
        payload = dict(
            StockMovementSerializer(movement, context={"request": request}).data
        )
        payload["replayed"] = replayed
        return Response(
            payload,
            status=(
                status.HTTP_200_OK if replayed else status.HTTP_201_CREATED
            ),
        )


class CustomerReturnListCreateView(APIView):
    """List branch-scoped returns or create one against an invoice line."""

    def get_permissions(self):
        if self.request.method == "POST":
            return [IsAuthenticated(), CanPostStockEntry()]
        return [IsAuthenticated()]

    def get(self, request):
        scope, branch_id = resolve_branch_filter(
            request.user, request.query_params.get("branch")
        )
        queryset = CustomerReturn.objects.select_related(
            "invoice", "invoice_line", "branch", "product", "variant", "actor"
        )
        if scope == "single":
            queryset = queryset.filter(branch_id=branch_id)

        raw_invoice = request.query_params.get("invoice") or self.kwargs.get("pk")
        invoice_id = parse_positive_id(raw_invoice, "invoice")
        if invoice_id is not None:
            queryset = queryset.filter(invoice_id=invoice_id)
        line_id = parse_positive_id(request.query_params.get("line"), "line")
        if line_id is not None:
            queryset = queryset.filter(invoice_line_id=line_id)
        return Response(
            CustomerReturnSerializer(queryset.order_by("-created_at", "-id"), many=True).data
        )

    def post(self, request, pk=None):
        if pk is None:
            raise NotFound(
                "Create returns with POST /api/pos/invoices/{id}/returns/."
            )
        invoice = PosInvoice.objects.filter(pk=pk).first()
        if invoice is None:
            raise NotFound("Invoice not found.")
        serializer = CustomerReturnWriteSerializer(
            data=request.data, context={"request": request, "invoice": invoice}
        )
        serializer.is_valid(raise_exception=True)
        record, replayed = create_customer_return(
            invoice, serializer.validated_data, request.user
        )
        payload = dict(
            CustomerReturnSerializer(
                CustomerReturn.objects.select_related(
                    "invoice", "invoice_line", "branch", "product", "variant", "actor"
                ).get(pk=record.pk)
            ).data
        )
        payload["replayed"] = replayed
        return Response(
            payload,
            status=status.HTTP_200_OK if replayed else status.HTTP_201_CREATED,
        )


class CustomerReturnDetailView(APIView):
    """Branch-scoped read of one recorded customer return."""

    permission_classes = [IsAuthenticated]

    def get(self, request, pk):
        scope, branch_id = resolve_branch_filter(
            request.user, request.query_params.get("branch")
        )
        queryset = CustomerReturn.objects.select_related(
            "invoice", "invoice_line", "branch", "product", "variant", "actor"
        )
        if scope == "single":
            queryset = queryset.filter(branch_id=branch_id)
        record = queryset.filter(pk=pk).first()
        if record is None:
            raise NotFound("Customer return not found.")
        return Response(CustomerReturnSerializer(record).data)


class StockMovementHistoryView(generics.ListAPIView):
    serializer_class = StockMovementSerializer

    def get_queryset(self):
        params = self.request.query_params
        scope, branch_id = resolve_branch_filter(
            self.request.user, params.get("branch")
        )
        queryset = StockMovement.objects.select_related(
            "branch", "product", "variant", "actor"
        )
        if scope == "single":
            queryset = queryset.filter(branch_id=branch_id)

        entry_type = (params.get("entry_type") or "").strip()
        if entry_type:
            queryset = queryset.filter(entry_type=entry_type)

        product_id = parse_positive_id(params.get("product"), "product")
        if product_id is not None:
            queryset = queryset.filter(product_id=product_id)

        variant_id = parse_positive_id(params.get("variant"), "variant")
        if variant_id is not None:
            queryset = queryset.filter(variant_id=variant_id)

        query = (params.get("q") or "").strip()
        if query:
            queryset = queryset.filter(
                Q(product__name__icontains=query)
                | Q(product__sku__icontains=query)
                | Q(product__barcode__icontains=query)
                | Q(variant__name__icontains=query)
                | Q(variant__sku__icontains=query)
                | Q(variant__barcode__icontains=query)
                | Q(reference__icontains=query)
                | Q(note__icontains=query)
                | Q(adjustment_reason__icontains=query)
            )
        return queryset.order_by("-posted_at", "-id")


def transfer_queryset_for(user, raw_branch=None):
    """Scope transfer visibility to branches the caller is assigned to."""

    scope, branch_id = resolve_branch_filter(user, raw_branch)
    queryset = StockTransfer.objects.select_related(
        "source_branch",
        "destination_branch",
        "requested_by",
        "approved_by",
        "dispatched_by",
        "received_by",
        "cancelled_by",
    ).prefetch_related(
        "lines__product",
        "lines__variant",
        "lines__receipt_movements",
        "events__actor",
    )
    if scope == "single":
        queryset = queryset.filter(
            Q(source_branch_id=branch_id) | Q(destination_branch_id=branch_id)
        )
    return queryset


class StockTransferListView(generics.ListCreateAPIView):
    """Branch-scoped transfer queue and request creation."""

    serializer_class = StockTransferSerializer
    transfer_action = "request"

    def get_permissions(self):
        if self.request.method == "POST":
            return [IsAuthenticated(), CanManageTransfers()]
        return [IsAuthenticated()]

    def get_serializer_class(self):
        if self.request.method == "POST":
            return StockTransferCreateSerializer
        return StockTransferSerializer

    def get_queryset(self):
        params = self.request.query_params
        queryset = transfer_queryset_for(
            self.request.user, params.get("branch")
        )
        status_value = (params.get("status") or "").strip()
        if status_value:
            if status_value not in dict(TRANSFER_STATUS_CHOICES):
                raise ValidationError({"status": "Unknown transfer status."})
            queryset = queryset.filter(status=status_value)

        direction = (params.get("direction") or "").strip().lower()
        if direction == "outgoing":
            queryset = queryset.filter(source_branch_id=self.request.user.branch_id)
        elif direction == "incoming":
            queryset = queryset.filter(
                destination_branch_id=self.request.user.branch_id
            )

        product_id = parse_positive_id(params.get("product"), "product")
        if product_id is not None:
            queryset = queryset.filter(lines__product_id=product_id)

        query = (params.get("q") or "").strip()
        if query:
            queryset = queryset.filter(
                Q(reference__icontains=query)
                | Q(external_reference__icontains=query)
                | Q(lines__product__sku__icontains=query)
                | Q(lines__variant__sku__icontains=query)
            )
        return queryset.distinct().order_by("-requested_at", "-id")

    def create(self, request, *args, **kwargs):
        serializer = StockTransferCreateSerializer(
            data=request.data, context={"request": request}
        )
        serializer.is_valid(raise_exception=True)
        transfer, replayed = create_transfer(serializer.validated_data, request.user)
        payload = dict(StockTransferSerializer(transfer).data)
        payload["replayed"] = replayed
        return Response(
            payload,
            status=status.HTTP_200_OK if replayed else status.HTTP_201_CREATED,
        )


class StockTransferDetailView(generics.RetrieveAPIView):
    serializer_class = StockTransferSerializer
    permission_classes = [IsAuthenticated]

    def get_queryset(self):
        return transfer_queryset_for(self.request.user)


class StockTransferActionView(APIView):
    """Shared action handler for transfer state transitions."""

    permission_classes = [IsAuthenticated, CanManageTransfers]
    transfer_action = None
    action_service = None

    def post(self, request, pk):
        serializer = StockTransferActionSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        transfer, replayed = self.action_service(
            pk, serializer.validated_data, request.user
        )
        payload = dict(StockTransferSerializer(transfer).data)
        payload["replayed"] = replayed
        return Response(
            payload,
            status=status.HTTP_200_OK if replayed else status.HTTP_201_CREATED,
        )


class StockTransferApproveView(StockTransferActionView):
    transfer_action = "approve"
    action_service = staticmethod(approve_transfer)


class StockTransferDispatchView(StockTransferActionView):
    transfer_action = "dispatch"
    action_service = staticmethod(dispatch_transfer)


class StockTransferReceiveView(StockTransferActionView):
    transfer_action = "receive"
    action_service = staticmethod(receive_transfer)


class StockTransferCancelView(StockTransferActionView):
    transfer_action = "cancel"
    action_service = staticmethod(cancel_transfer)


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


def _vendor_bill_queryset(user, raw_branch=None):
    """Branch-scoped vendor bill queryset with ledger relations prefetched."""

    scope, branch_id = resolve_branch_filter(user, raw_branch)
    queryset = VendorBill.objects.select_related(
        "branch", "supplier", "created_by"
    ).prefetch_related(
        "lines__product",
        "lines__variant",
        "payments__recorded_by",
        "supplier_returns__actor",
        "supplier_returns__lines__bill_line",
        "supplier_returns__credit",
    )
    if scope == "single":
        queryset = queryset.filter(branch_id=branch_id)
    return queryset


def _vendor_bill_for_write(user, bill_id):
    """Resolve a bill only inside the authenticated user's stock-write scope."""

    bill = VendorBill.objects.select_related("branch", "supplier").filter(
        pk=bill_id
    ).first()
    if bill is None:
        raise NotFound("Vendor bill not found.")
    branch = resolve_stock_branch_for_write(user, bill.branch.code)
    if branch.pk != bill.branch_id:
        raise PermissionDenied("You may only access your assigned branch.")
    return bill


class SupplierListView(generics.ListAPIView):
    """Active supplier choices for bill creation (never branch-scoped)."""

    permission_classes = [IsAuthenticated]
    serializer_class = SupplierSerializer

    def get_queryset(self):
        return Supplier.objects.filter(is_active=True).order_by("name", "code")


class VendorBillListCreateView(APIView):
    """List branch-scoped bills or record a new supplier bill."""

    def get_permissions(self):
        if self.request.method == "POST":
            return [IsAuthenticated(), CanPostStockEntry()]
        return [IsAuthenticated()]

    def get(self, request):
        queryset = _vendor_bill_queryset(
            request.user, request.query_params.get("branch")
        )
        supplier = parse_positive_id(
            request.query_params.get("supplier"), "supplier"
        )
        if supplier is not None:
            queryset = queryset.filter(supplier_id=supplier)
        settlement = request.query_params.get("settlement")
        if settlement in {"unpaid", "partially_paid", "paid"}:
            bills = [bill.pk for bill in queryset if bill.settlement_status == settlement]
            queryset = queryset.filter(pk__in=bills)
        receipt_status = request.query_params.get("receipt")
        if receipt_status == "received":
            queryset = queryset.filter(received_at__isnull=False)
        elif receipt_status == "pending":
            queryset = queryset.filter(received_at__isnull=True)
        search = (request.query_params.get("search") or "").strip()
        if search:
            queryset = queryset.filter(
                Q(bill_number__icontains=search)
                | Q(supplier_invoice_ref__icontains=search)
                | Q(supplier__name__icontains=search)
            )
        return Response(
            VendorBillSerializer(queryset, many=True, context={"request": request}).data
        )

    def post(self, request):
        serializer = VendorBillCreateSerializer(
            data=request.data, context={"request": request}
        )
        serializer.is_valid(raise_exception=True)
        bill, replayed = serializer.save()
        payload = dict(
            VendorBillSerializer(bill, context={"request": request}).data
        )
        payload["replayed"] = replayed
        return Response(
            payload,
            status=(
                status.HTTP_200_OK if replayed else status.HTTP_201_CREATED
            ),
        )


class VendorBillDetailView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request, pk):
        bill = _vendor_bill_queryset(
            request.user, request.query_params.get("branch")
        ).filter(pk=pk).first()
        if bill is None:
            raise NotFound("Vendor bill not found.")
        return Response(VendorBillSerializer(bill, context={"request": request}).data)


class VendorBillReceiveView(APIView):
    """Receive the full bill once through the shared stock entry path."""

    permission_classes = [IsAuthenticated, CanPostStockEntry]

    def post(self, request, pk):
        bill = _vendor_bill_for_write(request.user, pk)
        serializer = VendorBillReceiveSerializer(
            data=request.data, context={"request": request, "bill": bill}
        )
        serializer.is_valid(raise_exception=True)
        bill, receipt, replayed = serializer.save()
        payload = dict(
            VendorBillSerializer(bill, context={"request": request}).data
        )
        payload["replayed"] = replayed
        payload["receipt"] = {
            "id": receipt.pk,
            "retry_uuid": str(receipt.retry_uuid),
            "received_at": receipt.received_at,
            "received_by": receipt.received_by.email,
        }
        return Response(
            payload,
            status=(
                status.HTTP_200_OK if replayed else status.HTTP_201_CREATED
            ),
        )


class VendorBillPaymentView(APIView):
    """Record a full or partial settlement without touching stock."""

    permission_classes = [IsAuthenticated, CanPostStockEntry]

    def post(self, request, pk):
        bill = _vendor_bill_for_write(request.user, pk)
        serializer = VendorBillPaymentCreateSerializer(
            data=request.data, context={"request": request, "bill": bill}
        )
        serializer.is_valid(raise_exception=True)
        bill, payment, replayed = serializer.save()
        payload = dict(
            VendorBillSerializer(bill, context={"request": request}).data
        )
        payload["replayed"] = replayed
        payload["payment"] = VendorBillPaymentSerializer(payment).data
        return Response(
            payload,
            status=(
                status.HTTP_200_OK if replayed else status.HTTP_201_CREATED
            ),
        )


class SupplierReturnListCreateView(APIView):
    """List supplier-return history or post a new stock return batch."""

    def get_permissions(self):
        if self.request.method == "POST":
            return [IsAuthenticated(), CanPostStockEntry()]
        return [IsAuthenticated()]

    def get(self, request, pk):
        bill = _vendor_bill_queryset(
            request.user, request.query_params.get("branch")
        ).filter(pk=pk).first()
        if bill is None:
            raise NotFound("Vendor bill not found.")
        returns = (
            bill.supplier_returns.select_related("actor")
            .prefetch_related("lines__bill_line", "credit")
            .order_by("-created_at", "-id")
        )
        return Response(
            SupplierReturnSerializer(returns, many=True, context={"request": request}).data
        )

    def post(self, request, pk):
        bill = _vendor_bill_for_write(request.user, pk)
        serializer = SupplierReturnCreateSerializer(
            data=request.data, context={"request": request, "bill": bill}
        )
        serializer.is_valid(raise_exception=True)
        bill, return_batch, replayed = serializer.save()
        payload = dict(
            VendorBillSerializer(bill, context={"request": request}).data
        )
        payload["replayed"] = replayed
        payload["supplier_return"] = SupplierReturnSerializer(
            return_batch, context={"request": request}
        ).data
        return Response(
            payload,
            status=(
                status.HTTP_200_OK if replayed else status.HTTP_201_CREATED
            ),
        )


class SupplierReturnCreditView(APIView):
    """Confirm a recorded return's credit against the current bill payable."""

    permission_classes = [IsAuthenticated, CanPostStockEntry]

    def post(self, request, pk, return_pk):
        bill = _vendor_bill_for_write(request.user, pk)
        return_batch = SupplierReturnBatch.objects.filter(
            pk=return_pk, bill=bill
        ).first()
        if return_batch is None:
            raise NotFound("Supplier return not found.")
        serializer = SupplierReturnCreditCreateSerializer(
            data=request.data,
            context={
                "request": request,
                "bill": bill,
                "return_batch": return_batch,
            },
        )
        serializer.is_valid(raise_exception=True)
        bill, return_batch, credit, replayed = serializer.save()
        payload = dict(
            VendorBillSerializer(bill, context={"request": request}).data
        )
        payload["replayed"] = replayed
        payload["credit"] = SupplierReturnCreditSerializer(credit).data
        return Response(
            payload,
            status=(
                status.HTTP_200_OK if replayed else status.HTTP_201_CREATED
            ),
        )

