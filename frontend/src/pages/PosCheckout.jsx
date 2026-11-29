import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import api from "../api";
import { getStoredUser } from "../auth";
import AppShell from "../components/AppShell";
import {
  getCustomerCapabilities,
  handleUnauthorized,
  isValidPhoneInput,
  mapCustomerFieldErrors,
  normalizePhone,
} from "../customerHelpers";
import {
  FULFILLMENT_EXTERNAL,
  FULFILLMENT_IN_STOCK,
  buildQuotePayload,
  cartKey,
  eligiblePromotionsForLine,
  formatCurrency,
  formatOrderDate,
  parseApiError,
  phoneForLookup,
  rankStockProducts,
  saleLineFingerprint,
  saleLinePayload,
  sellableItems,
} from "../posHelpers";
import { getPrescriptionCapabilities } from "../prescriptionHelpers";
import { returnDisplayId } from "../customerReturnHelpers";

const EMPTY_REGISTER = { name: "", phone: "", email: "", address: "", branch: "" };
const EMPTY_DUPLICATES = { checked: false, exact: [], possible: [], acknowledged: false };

function paymentMethodLabel(method) {
  return { cash: "Cash", gpay: "GPay", card: "Card", upi: "UPI" }[method] || method;
}

function newTender(method = "cash", amount = "") {
  return { method, amount: String(amount), reference: "" };
}

const REFUND_REASONS = [
  { value: "customer_request", label: "Customer request" },
  { value: "invoice_cancellation", label: "Invoice cancellation" },
  { value: "other", label: "Other" },
];

const CANCELLATION_REASONS = [
  { value: "customer_request", label: "Customer request" },
  { value: "data_error", label: "Data entry error" },
  { value: "other", label: "Other" },
];

function numeric(value) {
  const amount = Number(value);
  return Number.isFinite(amount) ? amount : 0;
}

function reasonLabel(value, reasons) {
  return reasons.find((reason) => reason.value === value)?.label || value || "—";
}

function newRefundTender(method = "cash", paymentId = "") {
  return {
    payment: paymentId === "" || paymentId === null ? "" : String(paymentId),
    method,
    amount: "",
    reference: "",
  };
}

function refundedAgainstPayment(invoice, paymentId) {
  if (paymentId === "" || paymentId === null) return 0;
  return (invoice?.refunds || []).reduce(
    (total, batch) =>
      total +
      (batch.tenders || [])
        .filter((tender) => Number(tender.payment) === Number(paymentId))
        .reduce((sum, tender) => sum + numeric(tender.amount), 0),
    0,
  );
}

/** Client-side guard that mirrors the server's external-line requirement. */
function externalLineIssue(line) {
  if (line.fulfillment !== FULFILLMENT_EXTERNAL) return "";
  if (!line.prescription) {
    return "Select a saved external prescription before finalizing.";
  }
  return "";
}

function initials(name) {
  return String(name || "?")
    .split(/\s+/)
    .filter(Boolean)
    .slice(0, 2)
    .map((part) => part[0].toUpperCase())
    .join("");
}

export default function PosCheckoutPage() {
  const navigate = useNavigate();
  const [searchParams] = useSearchParams();
  const invoiceDeepLinkId = searchParams.get("invoice");
  const user = useMemo(() => getStoredUser(), []);
  const capabilities = getCustomerCapabilities(user);
  const prescriptionCapabilities = getPrescriptionCapabilities(user);
  const canLinkPrescriptions = prescriptionCapabilities.canView;
  const isSuperAdmin = Boolean(capabilities.isSuperAdmin || user?.is_superuser);
  const assignedBranchCode = user?.branch?.code || "";
  const canManageReversals =
    isSuperAdmin || (user?.role === "manager" && Boolean(assignedBranchCode));
  const canRecordReturn = canManageReversals;

  const [branches, setBranches] = useState([]);
  const [branchCode, setBranchCode] = useState(assignedBranchCode);
  const [query, setQuery] = useState("");
  const [results, setResults] = useState([]);
  const [searching, setSearching] = useState(false);
  const [searchMessage, setSearchMessage] = useState(
    "Scan a barcode or search by SKU to begin.",
  );
  const [searchError, setSearchError] = useState("");
  const [selectedVariants, setSelectedVariants] = useState({});
  const [cart, setCart] = useState({});
  const [notice, setNotice] = useState("");
  const [promotions, setPromotions] = useState([]);
  const [promotionsLoading, setPromotionsLoading] = useState(false);
  const [promotionError, setPromotionError] = useState("");

  const [customerOpen, setCustomerOpen] = useState(false);
  const [customerMode, setCustomerMode] = useState("search");
  const [customer, setCustomer] = useState(null);
  const [customerQuery, setCustomerQuery] = useState("");
  const [customers, setCustomers] = useState([]);
  const [customerLoading, setCustomerLoading] = useState(false);
  const [customerError, setCustomerError] = useState("");
  const [registerForm, setRegisterForm] = useState(EMPTY_REGISTER);
  const [registerErrors, setRegisterErrors] = useState({});
  const [registerError, setRegisterError] = useState("");
  const [duplicates, setDuplicates] = useState(EMPTY_DUPLICATES);
  const [registering, setRegistering] = useState(false);

  const [quote, setQuote] = useState(null);
  const [quoteKey, setQuoteKey] = useState("");
  const [quoting, setQuoting] = useState(false);
  const [quoteError, setQuoteError] = useState("");
  const [prescriptions, setPrescriptions] = useState([]);
  const [prescriptionsLoading, setPrescriptionsLoading] = useState(false);
  const [prescriptionError, setPrescriptionError] = useState("");
  const [finalizedOrderId, setFinalizedOrderId] = useState(null);
  const [salesExecutives, setSalesExecutives] = useState([]);
  const [salesExecutiveId, setSalesExecutiveId] = useState("");
  const [executiveError, setExecutiveError] = useState("");
  const [initialTenders, setInitialTenders] = useState([newTender()]);
  const [balanceTenders, setBalanceTenders] = useState([newTender()]);
  const [retryUuid, setRetryUuid] = useState("");
  const [balanceRetryUuid, setBalanceRetryUuid] = useState("");
  const [finalizing, setFinalizing] = useState(false);
  const [collectingBalance, setCollectingBalance] = useState(false);
  const [finalizeError, setFinalizeError] = useState("");
  const [invoice, setInvoice] = useState(null);
  const [refreshingInvoice, setRefreshingInvoice] = useState(false);
  const [invoiceReturns, setInvoiceReturns] = useState([]);
  const [invoiceActionError, setInvoiceActionError] = useState("");

  const [refundOpen, setRefundOpen] = useState(false);
  const [refundSaving, setRefundSaving] = useState(false);
  const [refundTenders, setRefundTenders] = useState([]);
  const [refundReason, setRefundReason] = useState("customer_request");
  const [refundReference, setRefundReference] = useState("");
  const [refundNote, setRefundNote] = useState("");
  const [refundRetryUuid, setRefundRetryUuid] = useState("");
  const [refundDialogError, setRefundDialogError] = useState("");

  const [cancelOpen, setCancelOpen] = useState(false);
  const [cancelSaving, setCancelSaving] = useState(false);
  const [cancelReason, setCancelReason] = useState("customer_request");
  const [cancelReference, setCancelReference] = useState("");
  const [cancelNote, setCancelNote] = useState("");
  const [cancelRetryUuid, setCancelRetryUuid] = useState("");
  const [cancelDialogError, setCancelDialogError] = useState("");

  const scanRef = useRef(null);
  const sellingBranchCode = isSuperAdmin ? branchCode : assignedBranchCode;
  const branchReady = Boolean(sellingBranchCode);

  function fail(err, fallback, setter) {
    if (handleUnauthorized(err, navigate)) return;
    setter(parseApiError(err, fallback));
  }

  useEffect(() => {
    if (!branchReady) {
      setPromotions([]);
      setPromotionError("");
      return undefined;
    }
    let active = true;
    setPromotionsLoading(true);
    const params = isSuperAdmin ? { branch: sellingBranchCode } : {};
    api
      .get("/pos/promotions/", { params })
      .then(({ data }) => {
        if (!active) return;
        setPromotions(Array.isArray(data) ? data : []);
        setPromotionError("");
      })
      .catch((err) => {
        if (!active || handleUnauthorized(err, navigate)) return;
        setPromotionError(parseApiError(err, "Eligible offers could not be loaded."));
      })
      .finally(() => {
        if (active) setPromotionsLoading(false);
      });
    return () => {
      active = false;
    };
  }, [branchReady, isSuperAdmin, navigate, sellingBranchCode]);

  const loadCustomers = useCallback(
    async (value = "") => {
      if (!customerOpen || customerMode !== "search") return;
      try {
        setCustomerLoading(true);
        const { data } = await api.get("/customers/", {
          params: value.trim() ? { q: value.trim() } : {},
        });
        setCustomers((data || []).slice(0, 20));
        setCustomerError("");
      } catch (err) {
        fail(err, "Customer lookup failed.", setCustomerError);
      } finally {
        setCustomerLoading(false);
      }
    },
    [customerMode, customerOpen, navigate],
  );

  useEffect(() => {
    if (!isSuperAdmin) return undefined;
    let active = true;
    api
      .get("/branches/")
      .then(({ data }) => {
        if (active) setBranches(data || []);
      })
      .catch((err) => fail(err, "Could not load branches.", setSearchError));
    return () => {
      active = false;
    };
  }, [isSuperAdmin, navigate]);

  useEffect(() => {
    if (!customerOpen || customerMode !== "search") return undefined;
    const timer = setTimeout(() => loadCustomers(customerQuery), 250);
    return () => clearTimeout(timer);
  }, [customerOpen, customerMode, customerQuery, loadCustomers]);

  useEffect(() => {
    if (isSuperAdmin && branchCode) {
      setRegisterForm((current) => ({ ...current, branch: branchCode }));
    }
  }, [branchCode, isSuperAdmin]);

  useEffect(() => {
    if (!branchReady) {
      setSalesExecutives([]);
      setSalesExecutiveId("");
      return undefined;
    }
    let active = true;
    const params = isSuperAdmin ? { branch: sellingBranchCode } : {};
    api
      .get("/pos/sales-executives/", { params })
      .then(({ data }) => {
        if (!active) return;
        const people = data || [];
        setSalesExecutives(people);
        setSalesExecutiveId((current) => {
          if (people.some((person) => String(person.id) === String(current))) {
            return current;
          }
          const signedIn = people.find((person) => person.email === user?.email);
          return signedIn ? String(signedIn.id) : "";
        });
        setExecutiveError("");
      })
      .catch((err) => {
        if (active) fail(err, "Could not load sales executives.", setExecutiveError);
      });
    return () => {
      active = false;
    };
  }, [branchReady, isSuperAdmin, sellingBranchCode, navigate, user?.email]);

  useEffect(() => {
    if (!invoice?.id) {
      setInvoiceReturns([]);
      return undefined;
    }
    let active = true;
    const params = { invoice: invoice.id };
    if (isSuperAdmin && sellingBranchCode) params.branch = sellingBranchCode;
    api
      .get("/customer-returns/", { params })
      .then(({ data }) => {
        if (active) setInvoiceReturns(Array.isArray(data) ? data : data?.results || []);
      })
      .catch((err) => {
        if (active && !handleUnauthorized(err, navigate)) setInvoiceReturns([]);
      });
    return () => {
      active = false;
    };
  }, [invoice, isSuperAdmin, navigate, sellingBranchCode]);

  useEffect(() => {
    if (!invoiceDeepLinkId || !branchReady) return undefined;
    let active = true;
    const params = isSuperAdmin ? { branch: sellingBranchCode } : {};
    api
      .get(`/pos/invoices/${invoiceDeepLinkId}/`, { params })
      .then(({ data }) => {
        if (active) {
          setInvoice(data);
          setFinalizeError("");
        }
      })
      .catch((err) => {
        if (active && !handleUnauthorized(err, navigate)) {
          setFinalizeError("The linked invoice could not be opened.");
        }
      });
    return () => {
      active = false;
    };
  }, [branchReady, invoiceDeepLinkId, isSuperAdmin, navigate, sellingBranchCode]);

  useEffect(() => {
    if (!customer?.id || !branchReady || !canLinkPrescriptions) {
      setPrescriptions([]);
      setPrescriptionError("");
      return undefined;
    }
    let active = true;
    const params = { customer: customer.id };
    if (isSuperAdmin) params.branch = sellingBranchCode;
    setPrescriptionsLoading(true);
    api
      .get("/prescriptions/", { params })
      .then(({ data }) => {
        if (!active) return;
        const eligible = (data || []).filter(
          (record) => record.source === "external",
        );
        setPrescriptions(eligible);
        setPrescriptionError("");
      })
      .catch((err) => {
        if (active) {
          fail(err, "Eligible prescriptions could not be loaded.", setPrescriptionError);
        }
      })
      .finally(() => {
        if (active) setPrescriptionsLoading(false);
      });
    return () => {
      active = false;
    };
  }, [
    customer?.id,
    branchReady,
    canLinkPrescriptions,
    isSuperAdmin,
    sellingBranchCode,
    navigate,
  ]);

  useEffect(() => {
    function onKeyDown(event) {
      if (event.key === "F2") {
        event.preventDefault();
        scanRef.current?.focus();
      }
      if (event.key === "Escape" && customerOpen && !registering) {
        setCustomerOpen(false);
      }
      if (event.key === "Escape" && refundOpen && !refundSaving) {
        setRefundOpen(false);
      }
      if (event.key === "Escape" && cancelOpen && !cancelSaving) {
        setCancelOpen(false);
      }
    }
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [
    cancelOpen,
    cancelSaving,
    customerOpen,
    refundOpen,
    refundSaving,
    registering,
  ]);

  const cartLines = useMemo(() => Object.values(cart), [cart]);
  const initialTenderTotal = useMemo(
    () => initialTenders.reduce((sum, tender) => sum + (Number(tender.amount) || 0), 0),
    [initialTenders],
  );
  const balanceTenderTotal = useMemo(
    () => balanceTenders.reduce((sum, tender) => sum + (Number(tender.amount) || 0), 0),
    [balanceTenders],
  );

  const originalPayments = useMemo(
    () =>
      (invoice?.original_payment_breakdown || invoice?.payments || []).map((payment) => ({
        id: payment.payment_id ?? payment.id,
        method: payment.method,
        amount: numeric(payment.amount),
        reference: payment.reference || "",
      })),
    [invoice],
  );
  const refundMethodOptions = useMemo(
    () =>
      (invoice?.refund_pending_by_method || []).map((row) => ({
        method: row.method,
        label: row.label || paymentMethodLabel(row.method),
        cap: numeric(row.amount),
      })),
    [invoice],
  );
  const remainingRefundable = Math.max(
    0,
    numeric(
      invoice?.remaining_refundable_amount ??
        invoice?.refund_pending_amount ??
        invoice?.paid,
    ),
  );
  const refundTotal = refundTenders.reduce(
    (sum, tender) => sum + numeric(tender.amount),
    0,
  );

  function refundLimitForRow(index) {
    const row = refundTenders[index];
    if (!row) return 0;
    const methodCap = refundMethodOptions.find(
      (option) => option.method === row.method,
    )?.cap;
    if (methodCap === undefined) return 0;
    const sameMethod = refundTenders.reduce(
      (sum, tender, rowIndex) =>
        rowIndex !== index && tender.method === row.method
          ? sum + numeric(tender.amount)
          : sum,
      0,
    );
    let limit = Math.max(0, methodCap - sameMethod);
    const payment = originalPayments.find(
      (candidate) => String(candidate.id) === String(row.payment),
    );
    if (payment) {
      const alreadyRefunded = refundedAgainstPayment(invoice, payment.id);
      const samePayment = refundTenders.reduce(
        (sum, tender, rowIndex) =>
          rowIndex !== index && String(tender.payment) === String(row.payment)
            ? sum + numeric(tender.amount)
            : sum,
        0,
      );
      limit = Math.min(
        limit,
        Math.max(0, numeric(payment.amount) - alreadyRefunded - samePayment),
      );
    }
    return Number(limit.toFixed(2));
  }

  const refundIssues = useMemo(() => {
    const issues = [];
    if (refundTenders.length === 0) {
      issues.push("Add at least one refund tender.");
    }
    if (refundTotal > remainingRefundable + 0.001) {
      issues.push(
        `Refund total cannot exceed the remaining ${formatCurrency(remainingRefundable)}.`,
      );
    }
    refundTenders.forEach((tender, index) => {
      const amount = numeric(tender.amount);
      const limit = refundLimitForRow(index);
      if (amount <= 0) {
        issues.push(`Enter an amount for refund tender ${index + 1}.`);
      } else if (amount > limit + 0.001) {
        issues.push(
          `Refund tender ${index + 1} exceeds its remaining ${formatCurrency(limit)} cap.`,
        );
      }
      if (tender.method !== "cash" && !String(tender.reference || "").trim()) {
        issues.push(`Add a reference for refund tender ${index + 1}.`);
      }
    });
    return issues;
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [invoice, originalPayments, refundMethodOptions, refundTenders, remainingRefundable]);

  const currentQuoteKey = useMemo(
    () =>
      JSON.stringify({
        branch: sellingBranchCode,
        customer: customer?.id || null,
        lines: cartLines.map(saleLineFingerprint),
      }),
    [cartLines, customer, sellingBranchCode],
  );

  function invalidateQuote() {
    setQuote(null);
    setQuoteKey("");
    setQuoteError("");
    setRetryUuid("");
    setFinalizeError("");
    setInitialTenders([newTender()]);
  }

  function addItemToCart(
    product,
    variantId,
    quantity = 1,
    fulfillment = FULFILLMENT_IN_STOCK,
  ) {
    if (invoice) return false;
    if (fulfillment === FULFILLMENT_EXTERNAL && !canLinkPrescriptions) {
      setSearchError(
        "A prescription view permission is required before an item can be sourced externally.",
      );
      return false;
    }
    const item = sellableItems(product).find(
      (entry) => (entry.variantId || null) === (variantId || null),
    );
    if (!item) {
      setSearchError(
        product.has_variants
          ? "Select the exact variant before adding this product."
          : "This product is not available as a saleable stock item.",
      );
      return false;
    }
    if (product.has_variants && !variantId) {
      setSearchError("Select the exact variant before adding this product.");
      return false;
    }
    if (fulfillment === FULFILLMENT_IN_STOCK && item.available < quantity) {
      setSearchError(
        `Only ${item.available} available at ${sellingBranchCode || "your branch"}.`,
      );
      return false;
    }

    const key = cartKey(product.id, item.variantId, fulfillment, null);
    const alreadyInCart = cart[key]?.quantity || 0;
    if (
      fulfillment === FULFILLMENT_IN_STOCK &&
      alreadyInCart + quantity > item.available
    ) {
      setSearchError(
        `Only ${item.available} available at ${sellingBranchCode || "your branch"}; ${alreadyInCart} already in cart.`,
      );
      return false;
    }

    setCart((current) => ({
      ...current,
      [key]: {
        productId: product.id,
        variantId: item.variantId,
        name: product.name,
        variantName: item.variantId ? item.name : null,
        sku: item.sku,
        barcode: item.barcode,
        available: item.available,
        quantity: (current[key]?.quantity || 0) + quantity,
        fulfillment,
        promotionId: null,
        prescription: null,
        lab_or_supplier: "",
        expected_date: "",
      },
    }));
    setNotice(
      `${product.name}${item.variantId ? ` · ${item.name}` : ""} added${
        fulfillment === FULFILLMENT_EXTERNAL ? " for external sourcing" : ""
      }.`,
    );
    setSearchError("");
    invalidateQuote();
    return true;
  }

  const runSearch = useCallback(
    async (rawQuery = query, { autoAdd = false } = {}) => {
      if (invoice) return;
      const text = String(rawQuery || "").trim();
      setQuery(text);
      setSearchError("");
      setNotice("");

      if (!text) {
        setResults([]);
        setSearchMessage("Enter a product name, SKU, or barcode to search.");
        return;
      }
      if (!branchReady) {
        setSearchError(
          isSuperAdmin
            ? "Select an active selling branch before scanning."
            : "Your account has no assigned selling branch.",
        );
        return;
      }

      try {
        setSearching(true);
        const params = { q: text };
        if (isSuperAdmin) params.branch = sellingBranchCode;
        const { data } = await api.get("/stock/items/", { params });
        const ranked = rankStockProducts(data.products, text);
        setResults(ranked);
        setSearchMessage(
          `${ranked.length} match${ranked.length === 1 ? "" : "es"} at ${data.branch?.code || sellingBranchCode}. Exact barcode/SKU matches are ranked first.`,
        );

        const defaults = {};
        ranked.forEach(({ product, exactVariantId }) => {
          defaults[product.id] = exactVariantId ||
            (product.has_variants ? "" : sellableItems(product)[0]?.variantId || "");
        });
        setSelectedVariants((current) => ({ ...current, ...defaults }));

        if (autoAdd && ranked.length > 0) {
          const best = ranked[0];
          if (best.rank === 0 && !best.product.has_variants) {
            addItemToCart(best.product, null, 1);
          } else if (best.rank === 0 && best.exactVariantId) {
            addItemToCart(best.product, best.exactVariantId, 1);
          } else if (best.product.has_variants) {
            setSearchError(
              "Exact variant required. Select the scanned variant before adding.",
            );
          }
        }
      } catch (err) {
        fail(err, "Product lookup failed.", setSearchError);
      } finally {
        setSearching(false);
      }
    },
    [addItemToCart, branchReady, isSuperAdmin, query, sellingBranchCode, navigate, invoice],
  );

  function handleSearchSubmit(event) {
    event.preventDefault();
    runSearch(query, { autoAdd: true });
  }

  function changeQuantity(key, delta) {
    if (invoice) return;
    const line = cart[key];
    if (!line) return;
    const next = line.quantity + delta;
    if (next <= 0) {
      removeLine(key);
      return;
    }
    if (line.fulfillment === FULFILLMENT_IN_STOCK && next > line.available) {
      setNotice(`Only ${line.available} available at ${sellingBranchCode}.`);
      return;
    }
    setCart((current) => ({
      ...current,
      [key]: { ...current[key], quantity: next },
    }));
    invalidateQuote();
  }

  function updateLine(key, field, value) {
    if (invoice) return;
    setCart((current) =>
      current[key] ? { ...current, [key]: { ...current[key], [field]: value } } : current,
    );
    invalidateQuote();
  }

  function setLineFulfillment(key, fulfillment) {
    if (invoice) return;
    const line = cart[key];
    if (!line || line.fulfillment === fulfillment) return;
    if (fulfillment === FULFILLMENT_EXTERNAL && !canLinkPrescriptions) {
      setQuoteError(
        "A prescription view permission is required before an item can be sourced externally.",
      );
      return;
    }
    const nextKey = cartKey(
      line.productId,
      line.variantId,
      fulfillment,
      line.promotionId || null,
    );
    setCart((current) => {
      const next = { ...current };
      delete next[key];
      next[nextKey] = {
        ...line,
        fulfillment,
        prescription: null,
        lab_or_supplier: "",
        expected_date: "",
      };
      return next;
    });
    setQuoteError("");
    invalidateQuote();
  }

  function setLinePromotion(key, rawPromotionId) {
    if (invoice) return;
    const line = cart[key];
    if (!line) return;
    const promotionId = rawPromotionId ? Number(rawPromotionId) : null;
    const nextKey = cartKey(
      line.productId,
      line.variantId,
      line.fulfillment,
      promotionId,
    );
    if (nextKey === key) return;
    setCart((current) => {
      const existing = current[key];
      if (!existing) return current;
      const next = { ...current };
      delete next[key];
      next[nextKey] = { ...existing, promotionId };
      return next;
    });
    invalidateQuote();
  }

  function removeLine(key) {
    if (invoice) return;
    setCart((current) => {
      const next = { ...current };
      delete next[key];
      return next;
    });
    invalidateQuote();
  }

  function clearCart() {
    if (invoice) return;
    setCart({});
    setNotice("Cart cleared.");
    invalidateQuote();
  }

  async function requestQuote() {
    if (invoice) return;
    if (cartLines.length === 0) {
      setQuoteError("Add at least one item before requesting a quote.");
      return;
    }
    if (!branchReady) {
      setQuoteError(
        isSuperAdmin
          ? "Select an active selling branch before requesting a quote."
          : "Your account has no assigned selling branch.",
      );
      return;
    }
    try {
      setQuoting(true);
      const { data } = await api.post(
        "/pos/quote/",
        buildQuotePayload({
          branchCode: isSuperAdmin ? sellingBranchCode : null,
          customerId: customer?.id || null,
          cart,
        }),
      );
      setQuote(data);
      setInvoice(null);
      setFinalizeError("");
      if (data.payment_methods?.length) {
        setInitialTenders((current) => {
          if (
            current.length === 1 &&
            (!current[0].amount || Number(current[0].amount) <= 0)
          ) {
            return [newTender(data.payment_methods[0], data.final_payable || "")];
          }
          return current.map((tender) => ({
            ...tender,
            method: data.payment_methods.includes(tender.method)
              ? tender.method
              : data.payment_methods[0],
          }));
        });
      } else {
        setInitialTenders([newTender()]);
      }
      setQuoteKey(
        JSON.stringify({
          branch: sellingBranchCode,
          customer: customer?.id || null,
          lines: cartLines.map(saleLineFingerprint),
        }),
      );
      setQuoteError("");
    } catch (err) {
      setQuote(null);
      fail(err, "The server quote could not be created.", setQuoteError);
    } finally {
      setQuoting(false);
    }
  }

  async function finalizeSale() {
    if (finalizing || !quoteIsFresh || !quote?.finalization_enabled) return;
    if (cartLines.length === 0 || quoteHasIssues) {
      setFinalizeError("Resolve the quote issues before finalizing.");
      return;
    }
    if (cartIssues.length > 0) {
      setFinalizeError(cartIssues[0]);
      return;
    }
    if (!customer?.id) {
      setFinalizeError("Select a customer before finalizing the sale.");
      return;
    }
    if (!salesExecutiveId) {
      setFinalizeError("Select the sales executive for this sale.");
      return;
    }
    const payments = initialTenders
      .filter((tender) => Number(tender.amount) > 0)
      .map((tender) => ({
        method: tender.method,
        amount: Number(tender.amount).toFixed(2),
        reference: tender.reference.trim(),
      }));
    if (payments.length === 0) {
      setFinalizeError("Enter at least one payment amount.");
      return;
    }
    if (initialTenderTotal > Number(quote.final_payable)) {
      setFinalizeError("Collection cannot exceed the invoice total.");
      return;
    }
    const requestKey = retryUuid || window.crypto.randomUUID();
    setRetryUuid(requestKey);
    const payload = {
      customer: customer.id,
      sales_executive: Number(salesExecutiveId),
      lines: cartLines.map(saleLinePayload),
      payments,
      retry_uuid: requestKey,
    };
    if (isSuperAdmin) payload.branch = sellingBranchCode;
    try {
      setFinalizing(true);
      setFinalizeError("");
      const { data } = await api.post("/pos/finalize/", payload);
      setInvoice(data);
      setQuoteError("");
      setBalanceTenders(
        data.balance !== "0.00"
          ? [
              newTender(
                data.rules_snapshot?.payment_methods?.[0] || "cash",
                data.balance,
              ),
            ]
          : [newTender(data.rules_snapshot?.payment_methods?.[0] || "cash")],
      );
      setBalanceRetryUuid("");
      setFinalizedOrderId(null);
      if (cartLines.some((line) => line.fulfillment === FULFILLMENT_EXTERNAL)) {
        try {
          const params = { invoice: data.id };
          if (isSuperAdmin) params.branch = sellingBranchCode;
          const { data: orders } = await api.get("/orders/", { params });
          setFinalizedOrderId(orders[0]?.id || null);
        } catch (err) {
          if (handleUnauthorized(err, navigate)) return;
          setNotice(
            `Invoice ${data.invoice_number} issued. The fulfillment order could not be loaded automatically; open Pending Orders to find it.`,
          );
        }
      }
      setNotice(
        `Invoice ${data.invoice_number} issued · ${data.status.replaceAll("_", " ")}.`,
      );
    } catch (err) {
      fail(err, "The sale could not be finalized.", setFinalizeError);
    } finally {
      setFinalizing(false);
    }
  }

  function updateTenders(setter, index, field, value, balance = false) {
    setter((current) =>
      current.map((tender, itemIndex) =>
        itemIndex === index ? { ...tender, [field]: value } : tender,
      ),
    );
    if (balance) setBalanceRetryUuid("");
    else setRetryUuid("");
    setFinalizeError("");
  }

  async function collectBalance() {
    if (!invoice?.id || collectingBalance) return;
    const payments = balanceTenders
      .filter((tender) => Number(tender.amount) > 0)
      .map((tender) => ({
        method: tender.method,
        amount: Number(tender.amount).toFixed(2),
        reference: tender.reference.trim(),
      }));
    if (payments.length === 0) {
      setFinalizeError("Enter at least one balance payment amount.");
      return;
    }
    if (balanceTenderTotal > Number(invoice.balance)) {
      setFinalizeError("Collection cannot exceed the outstanding balance.");
      return;
    }
    const requestKey = balanceRetryUuid || window.crypto.randomUUID();
    setBalanceRetryUuid(requestKey);
    const payload = { payments, retry_uuid: requestKey };
    if (isSuperAdmin) payload.branch = sellingBranchCode;
    try {
      setCollectingBalance(true);
      setFinalizeError("");
      const { data } = await api.post(
        `/pos/invoices/${invoice.id}/payments/`,
        payload,
      );
      setInvoice(data);
      setBalanceTenders(
        data.balance !== "0.00"
          ? [
              newTender(
                balanceTenders[0]?.method || "cash",
                data.balance,
              ),
            ]
          : [newTender(balanceTenders[0]?.method || "cash")],
      );
      setBalanceRetryUuid("");
      setNotice(
        data.balance === "0.00"
          ? `Invoice ${data.invoice_number} fully paid.`
          : `Balance collected. ${formatCurrency(data.balance)} remains.`,
      );
    } catch (err) {
      fail(err, "The balance could not be collected.", setFinalizeError);
    } finally {
      setCollectingBalance(false);
    }
  }

  async function refreshInvoice() {
    if (!invoice?.id || refreshingInvoice) return;
    try {
      setRefreshingInvoice(true);
      const params = isSuperAdmin ? { branch: sellingBranchCode } : {};
      const { data } = await api.get(`/pos/invoices/${invoice.id}/`, { params });
      setInvoice(data);
      setFinalizeError("");
      setInvoiceActionError("");
    } catch (err) {
      fail(err, "The invoice could not be refreshed.", setFinalizeError);
    } finally {
      setRefreshingInvoice(false);
    }
  }

  function openRefundDialog() {
    if (!invoice?.id || !canManageReversals || remainingRefundable <= 0) return;
    const options = refundMethodOptions.filter((option) => option.cap > 0);
    const tenders = options.map((option) => {
      const payment = originalPayments.find((item) => item.method === option.method);
      return newRefundTender(option.method, payment?.id ?? "");
    });
    setRefundTenders(tenders.length > 0 ? tenders : [newRefundTender()]);
    setRefundReason(
      invoice.is_cancelled ? "invoice_cancellation" : "customer_request",
    );
    setRefundReference("");
    setRefundNote("");
    setRefundDialogError("");
    setRefundRetryUuid(window.crypto.randomUUID());
    setInvoiceActionError("");
    setRefundOpen(true);
  }

  function closeRefundDialog() {
    if (!refundSaving) setRefundOpen(false);
  }

  function updateRefundTender(index, field, value) {
    setRefundTenders((current) =>
      current.map((tender, rowIndex) => {
        if (rowIndex !== index) return tender;
        const next = { ...tender, [field]: value };
        if (field === "method") {
          const payment = originalPayments.find((item) => item.method === value);
          next.payment = payment ? String(payment.id) : "";
          next.reference = "";
        }
        return next;
      }),
    );
    setRefundRetryUuid("");
  }

  function addRefundTender() {
    const options = refundMethodOptions.filter((option) => option.cap > 0);
    const option =
      options.find(
        (candidate) =>
          !refundTenders.some((tender) => tender.method === candidate.method),
      ) || options[0];
    const usedPayments = refundTenders
      .filter((tender) => tender.method === option?.method)
      .map((tender) => String(tender.payment));
    const payment = originalPayments.find(
      (item) =>
        item.method === option?.method && !usedPayments.includes(String(item.id)),
    );
    setRefundTenders((current) => [
      ...current,
      newRefundTender(option?.method || "cash", payment?.id ?? ""),
    ]);
    setRefundRetryUuid("");
  }

  function removeRefundTender(index) {
    setRefundTenders((current) => current.filter((_, rowIndex) => rowIndex !== index));
    setRefundRetryUuid("");
  }

  async function submitRefund(event) {
    event.preventDefault();
    if (!invoice?.id || refundSaving || !canManageReversals) return;
    if (refundIssues.length > 0) {
      setRefundDialogError(refundIssues[0]);
      return;
    }
    const tenders = refundTenders.map((tender) => ({
      ...(tender.payment ? { payment: Number(tender.payment) } : {}),
      method: tender.method,
      amount: numeric(tender.amount).toFixed(2),
      reference: String(tender.reference || "").trim(),
    }));
    const requestKey = refundRetryUuid || window.crypto.randomUUID();
    setRefundRetryUuid(requestKey);
    const payload = {
      tenders,
      reason: refundReason,
      reference: refundReference.trim(),
      note: refundNote.trim(),
      retry_uuid: requestKey,
    };
    if (isSuperAdmin) payload.branch = sellingBranchCode;
    try {
      setRefundSaving(true);
      setRefundDialogError("");
      setInvoiceActionError("");
      const { data } = await api.post(
        `/pos/invoices/${invoice.id}/refunds/`,
        payload,
      );
      setInvoice(data);
      setRefundRetryUuid("");
      setRefundOpen(false);
      setNotice(
        data.replayed
          ? `Refund ${formatCurrency(data.refund?.amount)} was already recorded.`
          : `Refund of ${formatCurrency(data.refund?.amount)} recorded.`,
      );
    } catch (err) {
      if (err?.response?.status === 409) setRefundRetryUuid("");
      fail(err, "The refund could not be recorded.", setRefundDialogError);
    } finally {
      setRefundSaving(false);
    }
  }

  function openCancelDialog() {
    if (!invoice?.id || !canManageReversals || invoice.is_cancelled) return;
    setCancelReason("customer_request");
    setCancelReference("");
    setCancelNote("");
    setCancelDialogError("");
    setCancelRetryUuid(window.crypto.randomUUID());
    setInvoiceActionError("");
    setCancelOpen(true);
  }

  function closeCancelDialog() {
    if (!cancelSaving) setCancelOpen(false);
  }

  async function submitCancel(event) {
    event.preventDefault();
    if (!invoice?.id || cancelSaving || !canManageReversals) return;
    const requestKey = cancelRetryUuid || window.crypto.randomUUID();
    setCancelRetryUuid(requestKey);
    const payload = {
      reason: cancelReason,
      reference: cancelReference.trim(),
      note: cancelNote.trim(),
      retry_uuid: requestKey,
    };
    if (isSuperAdmin) payload.branch = sellingBranchCode;
    try {
      setCancelSaving(true);
      setCancelDialogError("");
      setInvoiceActionError("");
      const { data } = await api.post(
        `/pos/invoices/${invoice.id}/cancel/`,
        payload,
      );
      setInvoice(data);
      setCancelRetryUuid("");
      setCancelOpen(false);
      setNotice(
        numeric(data.refund_pending_amount) > 0
          ? `Invoice ${data.invoice_number} cancelled. ${formatCurrency(data.refund_pending_amount)} is refund pending.`
          : `Invoice ${data.invoice_number} cancelled.`,
      );
    } catch (err) {
      if (err?.response?.status === 409) setCancelRetryUuid("");
      fail(err, "The invoice could not be cancelled.", setCancelDialogError);
    } finally {
      setCancelSaving(false);
    }
  }

  function openReturnForm() {
    if (!invoice?.id || !canRecordReturn) return;
    const branchQuery =
      isSuperAdmin && invoice.branch?.code
        ? `?branch=${encodeURIComponent(invoice.branch.code)}`
        : "";
    navigate(`/pos/invoices/${invoice.id}/returns/new${branchQuery}`);
  }

  function openReturnDetails(record) {
    if (!record?.id) return;
    const branchQuery =
      isSuperAdmin && record.branch?.code
        ? `?branch=${encodeURIComponent(record.branch.code)}`
        : "";
    navigate(`/returns/${record.id}${branchQuery}`);
  }

  function startNewSale() {
    setInvoice(null);
    setCart({});
    setCustomer(null);
    setQuote(null);
    setQuoteKey("");
    setRetryUuid("");
    setBalanceRetryUuid("");
    setFinalizedOrderId(null);
    setInitialTenders([newTender()]);
    setBalanceTenders([newTender()]);
    setFinalizeError("");
    setInvoiceActionError("");
    setRefundOpen(false);
    setCancelOpen(false);
    setRefundTenders([]);
    setRefundRetryUuid("");
    setCancelRetryUuid("");
    setNotice("Ready for a new sale.");
    setSearchError("");
  }

  function openCustomer(mode = "search") {
    if (invoice) return;
    setCustomerMode(mode);
    setCustomerOpen(true);
    setCustomerError("");
    setRegisterError("");
    if (mode === "search") {
      setCustomerQuery("");
      loadCustomers("");
    }
  }

  function selectCustomer(row) {
    if (invoice) return;
    const changed = String(row?.id || "") !== String(customer?.id || "");
    setCustomer(row);
    setCustomerOpen(false);
    if (changed) {
      setCart((current) =>
        Object.fromEntries(
          Object.entries(current).map(([key, line]) => [
            key,
            line.fulfillment === FULFILLMENT_EXTERNAL
              ? { ...line, prescription: null }
              : line,
          ]),
        ),
      );
    }
    setNotice(`Customer selected: ${row.name}.`);
    invalidateQuote();
  }

  function updateRegisterField(field, value) {
    setRegisterForm((current) => ({ ...current, [field]: value }));
    setRegisterErrors((current) => ({ ...current, [field]: "" }));
    setRegisterError("");
  }

  async function submitRegistration(event) {
    event.preventDefault();
    if (registering) return;

    const errors = {};
    if (registerForm.name.trim().length < 2) errors.name = "Enter at least two characters.";
    if (!isValidPhoneInput(registerForm.phone)) {
      errors.phone = "Use 8–15 digits. Spaces, +, - and brackets are allowed.";
    }
    if (
      registerForm.email.trim() &&
      !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(registerForm.email.trim())
    ) {
      errors.email = "Enter a valid email address.";
    }
    if (isSuperAdmin && !registerForm.branch) {
      errors.branch = "Select the originating branch for this customer.";
    }
    setRegisterErrors(errors);
    if (Object.keys(errors).length > 0) return;
    if (!capabilities.canManageCustomers) {
      setRegisterError("Your role cannot register customers.");
      return;
    }

    try {
      setRegistering(true);
      const name = registerForm.name.trim();
      const phone = phoneForLookup(registerForm.phone);
      const { data: matchData } = await api.post("/customers/duplicate-check/", {
        name,
        phone,
      });
      const exact = (matchData.exact_matches || []).filter(
        (match) => String(match.id) !== String(customer?.id || ""),
      );
      const possible = (matchData.possible_matches || []).filter(
        (match) => String(match.id) !== String(customer?.id || ""),
      );
      setDuplicates({
        checked: true,
        exact,
        possible,
        acknowledged: duplicates.acknowledged,
      });

      if (exact.length > 0) {
        setRegisterError("This mobile number already belongs to a customer. Select that profile instead.");
        return;
      }
      if (possible.length > 0 && !duplicates.acknowledged) {
        setRegisterError("Possible matching customers were found. Review them and confirm before registering.");
        return;
      }

      const payload = {
        name,
        phone,
        email: registerForm.email.trim(),
        address: registerForm.address.trim(),
      };
      if (isSuperAdmin) payload.branch = registerForm.branch;
      const { data: created } = await api.post("/customers/", payload);
      setRegisterForm(EMPTY_REGISTER);
      setDuplicates(EMPTY_DUPLICATES);
      selectCustomer(created);
    } catch (err) {
      if (err?.response?.status === 409 && err.response.data?.match) {
        setDuplicates((current) => ({
          ...current,
          checked: true,
          exact: [err.response.data.match],
        }));
      }
      setRegisterErrors(mapCustomerFieldErrors(err?.response?.data));
      fail(err, "The customer could not be registered.", setRegisterError);
    } finally {
      setRegistering(false);
    }
  }

  const quoteIsFresh = Boolean(quote && quoteKey === currentQuoteKey);
  const quoteHasIssues = Boolean(
    quote?.status === "blocked" ||
      (quote?.lines || []).some((line) => !line.sufficient),
  );
  const cartIssues = cartLines.map(externalLineIssue).filter(Boolean);
  const cartCount = cartLines.reduce((total, line) => total + line.quantity, 0);

  return (
    <AppShell contentClassName="app-content-pos">
      <div className="pos-page flex min-h-[calc(100vh-64px)] w-full flex-col bg-surface text-on-surface">
        <div className="flex w-full flex-col gap-space-md p-space-md lg:p-space-lg">
          <div className="flex flex-col lg:flex-row lg:items-center justify-between gap-space-sm bg-surface-container-lowest p-space-md rounded-xl shadow-sm">
            <div className="flex items-center gap-space-md flex-wrap">
              <div className="flex items-center gap-space-xs px-space-sm py-1 rounded-full bg-secondary-fixed text-on-secondary-fixed">
                <span className="w-2 h-2 rounded-full bg-secondary animate-ping" />
                <span className="font-label-sm text-label-sm uppercase tracking-wider">
                  POS Active Session
                </span>
              </div>
              <div className="h-4 w-px bg-surface-container-high hidden sm:block" />
              <div className="flex items-center gap-space-xs text-on-surface-variant font-label-md text-label-md">
                <span className="material-symbols-outlined text-[18px] text-secondary">
                  receipt_long
                </span>
                <span>Review</span>
                <strong className="text-on-surface font-semibold">draft quote only</strong>
              </div>
              <span className="px-space-xs py-0.5 rounded bg-surface-container text-on-surface-variant font-label-sm text-label-sm">
                {sellingBranchCode || "No selling branch"}
              </span>
            </div>
            <div className="flex items-center gap-space-md flex-wrap">
              <div className="flex items-center gap-space-xs px-space-md py-1.5 rounded-lg bg-surface-container text-on-surface shadow-inner">
                <span className="material-symbols-outlined text-on-tertiary-container text-[18px]">
                  barcode_scanner
                </span>
                <div className="flex flex-col">
                  <span className="font-label-sm text-label-sm text-on-tertiary-container font-semibold">
                    Scanner Ready
                  </span>
                  <span className="font-body-sm text-body-sm text-on-surface-variant">
                    {isSuperAdmin ? "Select branch, then scan" : "Scoped to your branch"}
                  </span>
                </div>
                <kbd className="px-1 py-0.5 bg-surface-container-lowest text-on-surface rounded text-[10px] font-semibold">
                  F2
                </kbd>
              </div>
              <button
                type="button"
                className="flex items-center gap-space-xs px-space-sm py-1.5 rounded-lg bg-surface-container-low hover:bg-surface-container-high text-on-surface font-label-sm text-label-sm"
                onClick={() => runSearch(query)}
                disabled={searching}
              >
                <span className="material-symbols-outlined text-[16px]">sync</span>
                <span>Refresh lookup</span>
              </button>
            </div>
          </div>

          {(notice || searchError || quoteError || customerError) && (
            <div className="flex flex-col gap-space-xs">
              {notice && (
                <div className="p-space-sm rounded-lg bg-secondary-fixed text-on-secondary-fixed font-body-sm text-body-sm">
                  {notice}
                </div>
              )}
              {searchError && (
                <div className="p-space-sm rounded-lg bg-error-container text-on-error-container font-body-sm text-body-sm">
                  {searchError}
                </div>
              )}
              {quoteError && (
                <div className="p-space-sm rounded-lg bg-error-container text-on-error-container font-body-sm text-body-sm">
                  {quoteError}
                </div>
              )}
              {customerError && (
                <div className="p-space-sm rounded-lg bg-error-container text-on-error-container font-body-sm text-body-sm">
                  {customerError}
                </div>
              )}
            </div>
          )}

          {isSuperAdmin && !branchCode && (
            <div className="bg-surface-container-lowest rounded-xl p-space-md shadow-sm flex flex-col gap-space-sm">
              <label className="font-label-sm text-label-sm text-on-surface-variant uppercase tracking-wider">
                Select active selling branch
                <select
                  className="mt-space-xs h-10 px-space-md rounded-lg bg-surface-container-low text-on-surface font-body-md text-body-md"
                  value={branchCode}
                  onChange={(event) => setBranchCode(event.target.value)}
                >
                  <option value="">Choose a branch…</option>
                  {branches.map((branch) => (
                    <option key={branch.id} value={branch.code}>
                      {branch.code} · {branch.name}
                    </option>
                  ))}
                </select>
              </label>
              <span className="font-body-sm text-body-sm text-on-surface-variant">
                Super Admin accounts must explicitly select the branch being sold from.
                This is independent of where a customer was registered.
              </span>
            </div>
          )}

          <div className="grid grid-cols-1 xl:grid-cols-12 gap-space-md items-start">
            <div className="xl:col-span-8 flex flex-col gap-space-md">
              <div className="bg-surface-container-lowest p-space-md rounded-xl shadow-sm flex flex-col gap-space-md">
                <form
                  id="pos-search-form"
                  onSubmit={handleSearchSubmit}
                  className="relative w-full flex items-center"
                >
                  <span className="material-symbols-outlined absolute left-3.5 text-on-surface-variant text-[20px] pointer-events-none">
                    search
                  </span>
                  <input
                    ref={scanRef}
                    aria-label="Barcode, SKU, or product name"
                    className="w-full h-10 pl-11 pr-28 rounded-lg bg-surface text-on-surface font-body-md text-body-md focus:bg-surface-container-lowest focus:ring-2 focus:ring-secondary outline-none"
                    placeholder="Scan barcode or search by product name, SKU, or Code 128 barcode (F2)..."
                    value={query}
                    onChange={(event) => setQuery(event.target.value)}
                  />
                  <div className="absolute right-2.5 flex items-center gap-1.5">
                    <span className="px-1.5 py-0.5 rounded bg-surface-container-high text-on-surface-variant font-label-sm text-label-sm">
                      F2
                    </span>
                    {query && (
                      <button
                        type="button"
                        className="p-1 rounded text-on-surface-variant hover:text-on-surface hover:bg-surface-container transition-colors bg-transparent"
                        aria-label="Clear search"
                        onClick={() => {
                          setQuery("");
                          setResults([]);
                          setSearchMessage("Enter a product name, SKU, or barcode to search.");
                        }}
                      >
                        <span className="material-symbols-outlined text-[18px]">clear</span>
                      </button>
                    )}
                  </div>
                </form>

                <div className="flex flex-col sm:flex-row gap-space-sm sm:items-center justify-between">
                  <div className="flex items-center gap-space-xs overflow-x-auto pb-1 scrollbar-none">
                    <span className="px-space-md py-1.5 rounded-full bg-primary text-on-primary font-label-sm text-label-sm whitespace-nowrap shadow-sm">
                      Exact barcode / SKU first
                    </span>
                    <span className="px-space-md py-1.5 rounded-full bg-surface-container text-on-surface font-label-sm text-label-sm whitespace-nowrap">
                      Branch {sellingBranchCode || "—"}
                    </span>
                    <span className="px-space-md py-1.5 rounded-full bg-surface-container text-on-surface font-label-sm text-label-sm whitespace-nowrap">
                      No legacy stock assigned to variants
                    </span>
                  </div>
                  <button
                    type="submit"
                    form="pos-search-form"
                    onClick={() => runSearch(query, { autoAdd: true })}
                    className="h-9 px-space-md rounded-lg bg-primary hover:bg-on-surface text-on-primary font-label-md text-label-md shadow-sm whitespace-nowrap"
                    disabled={searching}
                  >
                    {searching ? "Searching…" : "Scan / Search"}
                  </button>
                </div>
                <p className="font-body-sm text-body-sm text-on-surface-variant mb-0">
                  {searchMessage}
                </p>
              </div>

              <div className="grid grid-cols-1 md:grid-cols-2 2xl:grid-cols-3 gap-space-md">
                {results.map(({ product, rank, exactVariantId }) => {
                  const items = sellableItems(product);
                  const selectedVariant = selectedVariants[product.id] || "";
                  const selectedItem = items.find(
                    (item) => (item.variantId || "") === selectedVariant,
                  );
                  const displayItem = selectedItem || items[0];
                  return (
                    <div
                      key={product.id}
                      className="bg-surface-container-lowest rounded-xl p-space-md flex flex-col justify-between shadow-sm hover:shadow-md transition-shadow group relative overflow-hidden"
                    >
                      <div className="flex flex-col gap-space-xs">
                        <div className="flex items-start justify-between gap-1">
                          <span className="font-label-sm text-label-sm uppercase tracking-wider text-secondary font-semibold">
                            {product.brand || "Catalog item"}
                          </span>
                          {rank === 0 && (
                            <span className="px-1.5 py-0.5 rounded-full bg-tertiary-fixed text-on-tertiary-fixed font-label-sm text-label-sm font-semibold">
                              Exact match
                            </span>
                          )}
                        </div>
                        <h3 className="font-headline-md text-headline-md text-on-surface leading-snug font-semibold mb-0">
                          {product.name}
                        </h3>
                        <p className="font-body-sm text-body-sm text-on-surface-variant mb-0">
                          {product.category || "Optical retail item"}
                        </p>
                        <div className="bg-surface-container-low p-1.5 rounded-lg flex flex-col gap-0.5 text-on-surface-variant font-label-sm text-label-sm mt-1">
                          <div className="flex justify-between items-center gap-2">
                            <span className="font-mono truncate">{product.sku}</span>
                            {product.barcode && (
                              <span className="font-mono text-[10px] truncate">
                                {product.barcode}
                              </span>
                            )}
                          </div>
                          <div className="flex justify-between items-center">
                            <span>
                              {product.has_variants ? "Exact variant required" : "Standard item"}
                            </span>
                            <span
                              className={
                                displayItem?.available
                                  ? "text-on-tertiary-container font-semibold"
                                  : "text-error font-semibold"
                              }
                            >
                              {displayItem?.available || 0} at branch
                            </span>
                          </div>
                        </div>

                        {product.legacy_stock && product.has_variants && (
                          <div className="p-space-xs rounded bg-error-container text-on-error-container font-body-sm text-body-sm">
                            {product.legacy_stock.note}
                          </div>
                        )}

                        {product.has_variants ? (
                          <div className="flex flex-col gap-1 mt-1">
                            <span className="font-label-sm text-label-sm text-on-surface-variant uppercase tracking-wider">
                              Select exact variant
                            </span>
                            <div className="flex flex-wrap gap-1">
                              {items.length === 0 && (
                                <span className="font-body-sm text-body-sm text-error">
                                  No selectable variant stock at this branch.
                                </span>
                              )}
                              {items.map((item) => {
                                const active = (item.variantId || "") === selectedVariant;
                                return (
                                  <button
                                    key={item.variantId}
                                    type="button"
                                    onClick={() =>
                                      setSelectedVariants((current) => ({
                                        ...current,
                                        [product.id]: item.variantId,
                                      }))
                                    }
                                    disabled={
                                      item.available < 1 &&
                                      (!canLinkPrescriptions || !customer?.id)
                                    }
                                    className={`px-2 py-1 rounded-lg font-label-sm text-label-sm transition-colors ${
                                      active
                                        ? "bg-secondary text-on-secondary shadow-sm"
                                        : "bg-surface-container text-on-surface hover:bg-surface-container-high"
                                    }`}
                                  >
                                    {item.name} · {item.available}
                                  </button>
                                );
                              })}
                            </div>
                          </div>
                        ) : (
                          <span className="font-label-sm text-label-sm text-on-tertiary-container font-semibold">
                            Product-level stock applies only to this standard item.
                          </span>
                        )}
                      </div>

                      <div className="pt-space-md mt-space-sm flex items-center justify-between gap-space-sm">
                        <div>
                          <span className="font-label-sm text-label-sm text-on-surface-variant block">
                            Unit price
                          </span>
                          <span className="font-body-sm text-body-sm text-on-surface-variant">
                            confirmed by server quote
                          </span>
                        </div>
                        <div className="flex items-center gap-space-xs">
                          <button
                            type="button"
                            onClick={() =>
                              addItemToCart(
                                product,
                                selectedVariant || null,
                                1,
                                FULFILLMENT_EXTERNAL,
                              )
                            }
                            disabled={
                              !canLinkPrescriptions ||
                              !displayItem ||
                              !customer?.id
                            }
                            title={
                              canLinkPrescriptions
                                ? "Add as externally sourced line"
                                : "Prescription view permission is required"
                            }
                            className="h-9 px-space-sm rounded-lg bg-secondary-fixed text-on-secondary-fixed font-label-md text-label-md flex items-center gap-1 transition-colors"
                          >
                            <span className="material-symbols-outlined text-[16px]">
                              local_shipping
                            </span>
                            <span>External</span>
                          </button>
                          <button
                            type="button"
                            onClick={() =>
                              addItemToCart(product, selectedVariant || null, 1)
                            }
                            disabled={!displayItem || displayItem.available < 1}
                            className="h-9 px-space-md rounded-lg bg-primary hover:bg-on-surface text-on-primary font-label-md text-label-md flex items-center gap-1.5 transition-colors shadow-sm"
                          >
                            <span className="material-symbols-outlined text-[18px]">
                              add_shopping_cart
                            </span>
                            <span>Add</span>
                          </button>
                        </div>
                      </div>
                    </div>
                  );
                })}
              </div>

              <div className="bg-surface-container-lowest rounded-xl p-space-md shadow-sm flex flex-col gap-space-sm">
                <div className="flex items-center justify-between pb-space-xs">
                  <div className="flex items-center gap-space-xs">
                    <span className="material-symbols-outlined text-[20px] text-on-tertiary-container">
                      local_offer
                    </span>
                    <h2 className="font-headline-md text-headline-md text-on-surface font-bold mb-0">
                      Eligible offers
                    </h2>
                    <span className="px-2 py-0.5 rounded-full bg-secondary-fixed text-on-secondary-fixed font-label-sm text-label-sm font-bold ml-1">
                      {promotions.length}
                    </span>
                  </div>
                </div>

                {promotionsLoading && (
                  <div className="font-body-sm text-body-sm text-on-surface-variant">
                    Checking today’s promotions…
                  </div>
                )}
                {promotionError && (
                  <div className="p-space-sm rounded-lg bg-error-container text-on-error-container font-body-sm text-body-sm">
                    {promotionError}
                  </div>
                )}
                {!promotionsLoading && !promotionError && promotions.length === 0 && (
                  <div className="p-space-sm rounded-lg bg-surface-container-low text-on-surface-variant font-body-sm text-body-sm">
                    No dated promotions are active for this branch today.
                  </div>
                )}
                {promotions.length > 0 && (
                  <div className="flex flex-col gap-space-xs max-h-[180px] overflow-y-auto pr-1">
                    {promotions.map((promotion) => (
                      <div
                        key={promotion.id}
                        className="p-space-sm rounded-lg bg-surface-container-low flex flex-col gap-1"
                      >
                        <div className="flex items-start justify-between gap-space-xs">
                          <span className="font-label-md text-label-md text-on-surface font-semibold">
                            {promotion.name}
                          </span>
                          <span className="px-space-xs py-0.5 rounded-full bg-tertiary-fixed text-on-tertiary-fixed font-label-sm text-label-sm font-bold whitespace-nowrap">
                            {promotion.discount_percent}% off
                          </span>
                        </div>
                        <span className="font-body-sm text-body-sm text-on-surface-variant">
                          {promotion.scope === "all"
                            ? "All branches"
                            : `${promotion.branch?.code || "Branch"} · ${promotion.branch?.name || ""}`}
                          {" · "}
                          {formatOrderDate(promotion.start_date)} – {formatOrderDate(promotion.end_date)}
                        </span>
                        <span className="font-body-sm text-body-sm text-on-surface-variant">
                          {promotion.items
                            .map((item) =>
                              item.variant_name
                                ? `${item.name} · ${item.variant_name}`
                                : item.name,
                            )
                            .join(", ")}
                        </span>
                      </div>
                    ))}
                  </div>
                )}
              </div>

              <div className="bg-surface-container-lowest rounded-xl p-space-md shadow-sm flex flex-col gap-space-md">
                <div className="flex items-center justify-between pb-space-xs">
                  <div className="flex items-center gap-space-xs">
                    <span className="material-symbols-outlined text-[20px] text-primary">
                      shopping_basket
                    </span>
                    <h2 className="font-headline-md text-headline-md text-on-surface font-bold mb-0">
                      Active Cart
                    </h2>
                    <span className="px-2 py-0.5 rounded-full bg-primary-fixed text-on-primary-fixed font-label-sm text-label-sm font-bold ml-1">
                      {cartCount} {cartCount === 1 ? "unit" : "units"}
                    </span>
                  </div>
                  {cartLines.length > 0 && (
                    <button
                      type="button"
                      onClick={clearCart}
                      className="text-error hover:bg-error-container/40 p-1 rounded font-label-sm text-label-sm flex items-center gap-0.5 transition-colors bg-transparent"
                    >
                      <span className="material-symbols-outlined text-[16px]">delete_sweep</span>
                      <span>Clear</span>
                    </button>
                  )}
                </div>

                {cartLines.length === 0 ? (
                  <div className="p-space-md rounded-lg bg-surface-container-low text-on-surface-variant font-body-md text-body-md">
                    Scan a barcode or search by SKU to add stock from the selling branch.
                  </div>
                ) : (
                  <div className="flex flex-col gap-space-sm max-h-[340px] overflow-y-auto pr-1">
                    {cartLines.map((line) => {
                      const key = cartKey(
                        line.productId,
                        line.variantId,
                        line.fulfillment,
                        line.promotionId || null,
                      );
                      const isExternal =
                        line.fulfillment === FULFILLMENT_EXTERNAL;
                      const lineOffers = eligiblePromotionsForLine(
                        promotions,
                        line,
                      );
                      return (
                        <div
                          key={key}
                          className="bg-surface-container-low p-space-sm rounded-lg flex flex-col gap-space-sm"
                        >
                          <div className="flex flex-col md:flex-row md:items-start justify-between gap-space-sm">
                            <div className="flex flex-col">
                              <span className="font-label-md text-label-md text-on-surface font-semibold">
                                {line.name}
                                {line.variantName ? ` · ${line.variantName}` : ""}
                              </span>
                              <span className="font-mono text-[11px] text-on-surface-variant">
                                {line.sku}
                                {line.barcode ? ` · ${line.barcode}` : ""}
                              </span>
                              <span className="font-body-sm text-body-sm text-on-surface-variant">
                                {isExternal
                                  ? "Externally sourced — no branch stock is reserved"
                                  : `${line.available} available at ${sellingBranchCode}`}
                              </span>
                            </div>
                            <div className="flex items-center gap-space-sm shrink-0">
                              <div className="flex items-center rounded-lg bg-surface-container-lowest border border-outline-variant/30 overflow-hidden">
                                <button
                                  type="button"
                                  aria-label={`Decrease ${line.name} quantity`}
                                  className="w-8 h-8 text-on-surface hover:bg-surface-container-high bg-transparent"
                                  onClick={() => changeQuantity(key, -1)}
                                >
                                  −
                                </button>
                                <span className="w-8 text-center font-label-md text-label-md font-semibold">
                                  {line.quantity}
                                </span>
                                <button
                                  type="button"
                                  aria-label={`Increase ${line.name} quantity`}
                                  className="w-8 h-8 text-on-surface hover:bg-surface-container-high bg-transparent"
                                  onClick={() => changeQuantity(key, 1)}
                                  disabled={
                                    !isExternal && line.quantity >= line.available
                                  }
                                >
                                  +
                                </button>
                              </div>
                              <button
                                type="button"
                                aria-label={`Remove ${line.name}`}
                                className="text-on-surface-variant hover:text-error p-0.5 bg-transparent"
                                onClick={() => removeLine(key)}
                              >
                                <span className="material-symbols-outlined text-[18px]">close</span>
                              </button>
                            </div>
                          </div>

                          <div className="flex flex-wrap items-center gap-space-xs">
                            <button
                              type="button"
                              onClick={() =>
                                setLineFulfillment(key, FULFILLMENT_IN_STOCK)
                              }
                              className={`px-space-sm py-1 rounded-full font-label-sm text-label-sm font-semibold ${
                                !isExternal
                                  ? "bg-primary text-on-primary"
                                  : "bg-surface-container text-on-surface-variant"
                              }`}
                            >
                              Store stock
                            </button>
                            <button
                              type="button"
                              onClick={() =>
                                setLineFulfillment(key, FULFILLMENT_EXTERNAL)
                              }
                              disabled={!canLinkPrescriptions || !customer?.id}
                              className={`px-space-sm py-1 rounded-full font-label-sm text-label-sm font-semibold ${
                                isExternal
                                  ? "bg-secondary text-on-secondary"
                                  : "bg-surface-container text-on-surface-variant"
                              }`}
                            >
                              External sourcing
                            </button>
                            {isExternal && (
                              <span className="px-space-xs py-0.5 rounded bg-secondary-fixed text-on-secondary-fixed font-label-sm text-label-sm">
                                Creates a fulfillment order
                              </span>
                            )}
                          </div>

                          <label className="flex flex-col gap-1">
                            <span className="font-label-sm text-label-sm text-on-surface-variant uppercase tracking-wider">
                              Promotion · one per line
                            </span>
                            <select
                              aria-label={`Promotion for ${line.name}`}
                              value={line.promotionId || ""}
                              onChange={(event) =>
                                setLinePromotion(key, event.target.value)
                              }
                              disabled={lineOffers.length === 0}
                              className="h-9 w-full px-space-sm rounded-lg bg-surface-container-lowest text-on-surface font-body-sm text-body-sm"
                            >
                              <option value="">No promotion</option>
                              {lineOffers.map((offer) => (
                                <option key={offer.id} value={offer.id}>
                                  {offer.name} · {offer.discount_percent}% off
                                </option>
                              ))}
                            </select>
                            {line.promotionId &&
                              !lineOffers.some(
                                (offer) => offer.id === line.promotionId,
                              ) && (
                                <span className="font-body-sm text-body-sm text-error">
                                  This offer is no longer eligible at the selected branch.
                                </span>
                              )}
                          </label>

                          {isExternal && (
                            <div className="grid grid-cols-1 sm:grid-cols-3 gap-space-xs">
                              <label className="font-label-sm text-label-sm text-on-surface-variant">
                                Saved external prescription
                                <select
                                  aria-label={`Prescription for ${line.name}`}
                                  value={line.prescription || ""}
                                  onChange={(event) =>
                                    updateLine(
                                      key,
                                      "prescription",
                                      event.target.value
                                        ? Number(event.target.value)
                                        : null,
                                    )
                                  }
                                  className="mt-1 h-9 w-full px-space-sm rounded-lg bg-surface-container-lowest text-on-surface font-body-sm text-body-sm"
                                >
                                  <option value="">Select saved Rx…</option>
                                  {prescriptions.map((rx) => (
                                    <option key={rx.id} value={rx.id}>
                                      {rx.reference} · {formatOrderDate(rx.prescription_date)}
                                    </option>
                                  ))}
                                </select>
                              </label>
                              <label className="font-label-sm text-label-sm text-on-surface-variant">
                                Lab / supplier
                                <input
                                  aria-label={`Lab or supplier for ${line.name}`}
                                  value={line.lab_or_supplier || ""}
                                  onChange={(event) =>
                                    updateLine(
                                      key,
                                      "lab_or_supplier",
                                      event.target.value,
                                    )
                                  }
                                  maxLength={120}
                                  placeholder="Assign at dispatch"
                                  className="mt-1 h-9 w-full px-space-sm rounded-lg bg-surface-container-lowest text-on-surface font-body-sm text-body-sm"
                                />
                              </label>
                              <label className="font-label-sm text-label-sm text-on-surface-variant">
                                Expected date
                                <input
                                  aria-label={`Expected date for ${line.name}`}
                                  type="date"
                                  value={line.expected_date || ""}
                                  onChange={(event) =>
                                    updateLine(
                                      key,
                                      "expected_date",
                                      event.target.value,
                                    )
                                  }
                                  className="mt-1 h-9 w-full px-space-sm rounded-lg bg-surface-container-lowest text-on-surface font-body-sm text-body-sm"
                                />
                              </label>
                            </div>
                          )}
                          {isExternal && prescriptionError && (
                            <span className="font-body-sm text-body-sm text-error">
                              {prescriptionError}
                            </span>
                          )}
                          {isExternal &&
                            canLinkPrescriptions &&
                            prescriptions.length === 0 && (
                              <span className="font-body-sm text-body-sm text-on-surface-variant">
                                {prescriptionsLoading
                                  ? "Loading eligible prescriptions…"
                                  : "No saved external prescriptions were found for this customer and branch."}
                              </span>
                            )}
                        </div>
                      );
                    })}
                  </div>
                )}
              </div>
            </div>

            <div className="xl:col-span-4 flex flex-col gap-space-md xl:sticky xl:top-20">
              <div className="bg-surface-container-lowest rounded-xl p-space-md shadow-sm flex flex-col gap-space-sm">
                <div className="flex items-center justify-between">
                  <div className="flex items-center gap-space-xs text-on-surface font-label-md text-label-md">
                    <span className="material-symbols-outlined text-secondary text-[20px]">
                      person_check
                    </span>
                    <span>Attached Customer</span>
                  </div>
                  <button
                    type="button"
                    onClick={() => openCustomer("search")}
                    className="text-secondary hover:text-on-secondary-container font-label-sm text-label-sm font-semibold flex items-center gap-0.5 bg-transparent"
                  >
                    <span>{customer ? "Change" : "Select"}</span>
                    <span className="material-symbols-outlined text-[14px]">edit</span>
                  </button>
                </div>

                {customer ? (
                  <div className="bg-surface-container-low p-space-sm rounded-lg flex flex-col gap-space-xs">
                    <div className="flex items-center justify-between gap-space-sm">
                      <span className="font-headline-md text-headline-md text-on-surface font-bold">
                        {customer.name}
                      </span>
                      <span className="px-space-xs py-0.5 rounded bg-surface-container-high text-on-surface-variant font-label-sm text-label-sm font-mono">
                        #{customer.id}
                      </span>
                    </div>
                    <div className="flex items-center justify-between text-on-surface-variant font-body-sm text-body-sm">
                      <span className="flex items-center gap-1">
                        <span className="material-symbols-outlined text-[14px]">call</span>
                        {customer.phone}
                      </span>
                    </div>
                    <div className="flex items-center justify-between font-body-sm text-body-sm text-on-surface-variant">
                      <span>Registered at</span>
                      <span className="text-on-surface font-medium">
                        {customer.originating_branch_code ||
                          customer.originating_branch?.code ||
                          "—"}
                      </span>
                    </div>
                    <div className="mt-1 pt-1.5 flex items-center justify-between bg-surface-container-lowest px-2 py-1 rounded">
                      <span className="font-label-sm text-label-sm text-on-tertiary-container">
                        Selling branch is independent: {sellingBranchCode || "—"}
                      </span>
                    </div>
                  </div>
                ) : (
                  <div className="bg-surface-container-low p-space-sm rounded-lg flex flex-col gap-space-xs">
                    <span className="font-headline-md text-headline-md text-on-surface-variant">
                      Customer selection pending
                    </span>
                    <span className="font-body-sm text-body-sm text-on-surface-variant">
                      Search the shared customer directory or register a new customer. Originating
                      branch never restricts the selling branch.
                    </span>
                    <button
                      type="button"
                      onClick={() => openCustomer("search")}
                      className="h-9 px-space-md rounded-lg bg-primary hover:bg-on-surface text-on-primary font-label-md text-label-md"
                    >
                      Select customer
                    </button>
                  </div>
                )}
              </div>

              <div className="bg-surface-container-lowest rounded-xl p-space-md shadow-sm flex flex-col gap-space-md">
                <div className="flex items-center justify-between gap-space-sm">
                  <div className="flex items-center gap-space-xs">
                    <span className="material-symbols-outlined text-secondary text-[20px]">
                      calculate
                    </span>
                    <h3 className="font-headline-md text-headline-md text-on-surface mb-0">
                      Server Quote
                    </h3>
                  </div>
                  <button
                    type="button"
                    onClick={requestQuote}
                    disabled={quoting || cartLines.length === 0}
                    className="h-9 px-space-md rounded-lg bg-surface-container hover:bg-surface-container-high text-on-surface font-label-md text-label-md"
                  >
                    {quoting ? "Checking…" : "Refresh quote"}
                  </button>
                </div>

                {!quote && !quoteError && (
                  <div className="p-space-md rounded-lg bg-surface-container-low text-on-surface-variant font-body-sm text-body-sm">
                    Add items, then request a read-only quote. Prices and availability always
                    come from the server.
                  </div>
                )}

                {quote && (
                  <div className="flex flex-col gap-space-sm">
                    <div className="flex items-center justify-between gap-space-sm">
                      <span
                        className={`px-2 py-0.5 rounded-full font-label-sm text-label-sm font-semibold ${
                          quote.status === "blocked"
                            ? "bg-error-container text-on-error-container"
                            : "bg-secondary-fixed text-on-secondary-fixed"
                        }`}
                      >
                        {quote.status === "blocked" ? "Blocked" : "Ready for review"}
                      </span>
                      {!quoteIsFresh && (
                        <span className="font-label-sm text-label-sm text-error">
                          Cart changed — refresh required
                        </span>
                      )}
                    </div>

                    {quote.blocking_issues?.length > 0 && (
                      <div className="p-space-sm rounded-lg bg-error-container text-on-error-container flex flex-col gap-1">
                        {quote.blocking_issues.map((issue, index) => (
                          <span key={`${issue.line}-${index}`} className="font-body-sm text-body-sm">
                            Line {issue.line} ({issue.sku}): {issue.message}
                          </span>
                        ))}
                      </div>
                    )}

                    <div className="flex flex-col gap-1">
                      {(quote.lines || []).map((line) => (
                        <div
                          key={`${line.product}-${line.variant || "product"}-${line.fulfillment}-${line.promotion || "none"}`}
                          className="p-space-sm rounded-lg bg-surface-container-low flex flex-col gap-0.5"
                        >
                          <div className="flex items-start justify-between gap-space-sm">
                            <span className="font-label-md text-label-md text-on-surface font-semibold">
                              {line.name}
                              {line.variant_name ? ` · ${line.variant_name}` : ""}
                            </span>
                            <span className="font-label-md text-label-md font-semibold whitespace-nowrap">
                              {formatCurrency(line.line_total || line.line_subtotal)}
                            </span>
                          </div>
                          <span className="font-body-sm text-body-sm text-on-surface-variant">
                            {line.quantity} × {formatCurrency(line.unit_price)} · price from{" "}
                            {line.price_source} · {line.available_quantity} available at{" "}
                            {quote.branch?.code}
                          </span>
                          {line.promotion_name && (
                            <span className="flex flex-wrap items-center gap-space-xs">
                              <span className="px-2 py-0.5 rounded-full bg-tertiary-fixed text-on-tertiary-fixed font-label-sm text-label-sm font-semibold">
                                {line.promotion_name} · {line.discount_percent}% off
                              </span>
                              {Number(line.discount_amount || 0) > 0 && (
                                <span className="flex items-center gap-1 font-body-sm text-body-sm text-on-tertiary-container font-medium">
                                  <span className="material-symbols-outlined text-[14px]">
                                    local_offer
                                  </span>
                                  <span className="line-through text-on-surface-variant">
                                    {formatCurrency(line.line_subtotal)}
                                  </span>
                                  <span>−{formatCurrency(line.discount_amount)}</span>
                                </span>
                              )}
                            </span>
                          )}
                          {line.needs_sourcing ? (
                            <div className="flex flex-wrap items-center gap-space-xs">
                              <span className="px-2 py-0.5 rounded-full bg-secondary-fixed text-on-secondary-fixed font-label-sm text-label-sm font-semibold">
                                External sourcing · fulfillment order
                              </span>
                              {line.prescription_reference && (
                                <span className="font-mono text-[11px] text-on-surface-variant">
                                  Rx {line.prescription_reference}
                                </span>
                              )}
                              {line.lab_or_supplier && (
                                <span className="font-body-sm text-body-sm text-on-surface-variant">
                                  Lab · {line.lab_or_supplier}
                                </span>
                              )}
                              {line.expected_date && (
                                <span className="font-body-sm text-body-sm text-on-surface-variant">
                                  Expected {formatOrderDate(line.expected_date)}
                                </span>
                              )}
                            </div>
                          ) : (
                            <span className="font-body-sm text-body-sm text-on-surface-variant">
                              Store stock · deducted on finalization
                            </span>
                          )}
                          {line.issues?.length > 0 && (
                            <span className="font-body-sm text-body-sm text-error">
                              {line.issues.join(" ")}
                            </span>
                          )}
                        </div>
                      ))}
                    </div>

                    <div className="flex justify-between items-center font-body-md text-body-md text-on-surface-variant">
                      <span>Server-confirmed item subtotal</span>
                      <span className="font-mono text-on-surface font-medium">
                        {formatCurrency(quote.subtotal)}
                      </span>
                    </div>
                    {Number(quote.discount || 0) > 0 && (
                      <div className="flex justify-between items-center text-on-tertiary-container font-medium">
                        <span className="flex items-center gap-1 font-body-md text-body-md">
                          <span className="material-symbols-outlined text-[14px]">
                            local_offer
                          </span>
                          Item Discount
                        </span>
                        <span className="font-mono">−{formatCurrency(quote.discount)}</span>
                      </div>
                    )}
                    <div className="flex justify-between items-center font-body-md text-body-md text-on-surface-variant">
                      <span>GST · {quote.gst_price_basis || "price basis pending"}</span>
                      <span className="font-mono text-on-surface-variant">
                        {quote.gst_amount == null ? "pending rules" : formatCurrency(quote.gst_amount)}
                      </span>
                    </div>
                    {quote.taxable_subtotal != null && (
                      <div className="flex justify-between items-center font-body-md text-body-md text-on-surface-variant">
                        <span>Taxable value</span>
                        <span className="font-mono">{formatCurrency(quote.taxable_subtotal)}</span>
                      </div>
                    )}
                    <div className="p-space-sm rounded-lg bg-surface-container-low flex items-center justify-between gap-space-sm">
                      <div>
                        <span className="font-label-sm text-label-sm uppercase tracking-wider text-on-surface-variant font-semibold block">
                          Final payable
                        </span>
                        <span className="font-body-sm text-body-sm text-on-surface-variant">
                          {quote.final_payable_status.replaceAll("_", " ")}
                        </span>
                      </div>
                      <span className="font-headline-md text-headline-md text-secondary font-bold">
                        {quote.final_payable == null
                          ? "Pending"
                          : formatCurrency(quote.final_payable)}
                      </span>
                    </div>

                    {quote.unresolved_rules?.length > 0 && (
                      <div className="p-space-sm rounded-lg bg-surface-container-high/40 flex flex-col gap-1">
                        <span className="font-label-sm text-label-sm uppercase tracking-wider text-on-surface-variant font-semibold">
                          Unresolved business rules
                        </span>
                        {quote.unresolved_rules.map((rule) => (
                          <span key={rule.code} className="font-body-sm text-body-sm text-on-surface-variant">
                            {rule.message}
                          </span>
                        ))}
                      </div>
                    )}
                  </div>
                )}

                {quote && !invoice && (
                  <div className="flex flex-col gap-space-sm">
                    <div className="bg-surface-container-lowest p-space-md rounded-xl shadow-sm flex flex-col gap-space-sm">
                      <div className="flex items-center justify-between gap-space-sm">
                        <h3 className="font-headline-md text-headline-md text-on-surface mb-0">
                          Payment Collection
                        </h3>
                        <span className="px-space-xs py-0.5 rounded bg-secondary-fixed text-on-secondary-fixed font-label-sm text-label-sm">
                          Split payment · full or advance
                        </span>
                      </div>
                      <label className="font-label-sm text-label-sm text-on-surface-variant">
                        Sales executive
                        <select
                          aria-label="Sales executive"
                          value={salesExecutiveId}
                          onChange={(event) => {
                            setSalesExecutiveId(event.target.value);
                            setRetryUuid("");
                          }}
                          disabled={!quote.finalization_enabled || finalizing}
                          className="mt-1 h-10 w-full px-space-md rounded-lg bg-surface-container-low text-on-surface font-body-md text-body-md"
                        >
                          <option value="">Select sales executive…</option>
                          {salesExecutives.map((person) => (
                            <option key={person.id} value={person.id}>
                              {person.name}
                            </option>
                          ))}
                        </select>
                      </label>
                      {executiveError && (
                        <span className="font-body-sm text-body-sm text-error">
                          {executiveError}
                        </span>
                      )}
                      <div className="flex flex-col gap-space-sm">
                        {initialTenders.map((tender, index) => (
                          <div
                            key={`initial-tender-${index}`}
                            className="p-space-sm rounded-lg bg-surface-container-low flex flex-col gap-space-xs"
                          >
                            <div className="flex items-center justify-between">
                              <span className="font-label-sm text-label-sm text-on-surface-variant">
                                Tender {index + 1}
                              </span>
                              {initialTenders.length > 1 && (
                                <button
                                  type="button"
                                  aria-label={`Remove tender ${index + 1}`}
                                  onClick={() => {
                                    setInitialTenders((current) =>
                                      current.filter((_, itemIndex) => itemIndex !== index),
                                    );
                                    setRetryUuid("");
                                  }}
                                  className="text-error bg-transparent font-label-sm text-label-sm"
                                >
                                  Remove
                                </button>
                              )}
                            </div>
                            <div className="grid grid-cols-1 sm:grid-cols-2 gap-space-xs">
                              <label className="font-label-sm text-label-sm text-on-surface-variant">
                                Payment mode
                                <select
                                  aria-label={`Tender ${index + 1} payment mode`}
                                  value={tender.method}
                                  onChange={(event) =>
                                    updateTenders(
                                      setInitialTenders,
                                      index,
                                      "method",
                                      event.target.value,
                                    )
                                  }
                                  disabled={!quote.finalization_enabled || finalizing}
                                  className="mt-1 h-10 w-full px-space-md rounded-lg bg-surface-container-lowest text-on-surface font-body-md text-body-md"
                                >
                                  {(quote.payment_methods || []).map((method) => (
                                    <option key={method} value={method}>
                                      {paymentMethodLabel(method)}
                                    </option>
                                  ))}
                                </select>
                              </label>
                              <label className="font-label-sm text-label-sm text-on-surface-variant">
                                Amount
                                <input
                                  aria-label={`Tender ${index + 1} amount`}
                                  type="number"
                                  min="0"
                                  step="0.01"
                                  inputMode="decimal"
                                  value={tender.amount}
                                  onChange={(event) =>
                                    updateTenders(
                                      setInitialTenders,
                                      index,
                                      "amount",
                                      event.target.value,
                                    )
                                  }
                                  disabled={!quote.finalization_enabled || finalizing}
                                  className="mt-1 h-10 w-full px-space-md rounded-lg bg-surface-container-lowest text-on-surface font-body-md text-body-md"
                                />
                              </label>
                            </div>
                            {quote.payment_reference_required?.includes(tender.method) && (
                              <label className="font-label-sm text-label-sm text-on-surface-variant">
                                Payment reference · required
                                <input
                                  aria-label={`Tender ${index + 1} payment reference`}
                                  value={tender.reference}
                                  onChange={(event) =>
                                    updateTenders(
                                      setInitialTenders,
                                      index,
                                      "reference",
                                      event.target.value,
                                    )
                                  }
                                  disabled={!quote.finalization_enabled || finalizing}
                                  maxLength={120}
                                  className="mt-1 h-10 w-full px-space-md rounded-lg bg-surface-container-lowest text-on-surface font-body-md text-body-md"
                                />
                              </label>
                            )}
                          </div>
                        ))}
                        <button
                          type="button"
                          onClick={() => {
                            const method =
                              (quote.payment_methods || []).find(
                                (candidate) =>
                                  !initialTenders.some((tender) => tender.method === candidate),
                              ) || quote.payment_methods?.[0] || "cash";
                            setInitialTenders((current) => [...current, newTender(method)]);
                            setRetryUuid("");
                          }}
                          disabled={!quote.finalization_enabled || finalizing}
                          className="h-9 rounded-lg bg-surface-container text-on-surface font-label-md text-label-md"
                        >
                          + Add tender
                        </button>
                      </div>
                      <div className="p-space-sm rounded-lg bg-surface-container-low flex items-center justify-between gap-space-sm">
                        <div>
                          <span className="font-label-sm text-label-sm uppercase tracking-wider text-on-surface-variant font-semibold block">
                            {initialTenderTotal >= Number(quote.final_payable || 0)
                              ? "Full payment"
                              : "Advance collected"}
                          </span>
                          <span className="font-body-sm text-body-sm text-on-surface-variant">
                            Outstanding after this collection
                          </span>
                        </div>
                        <strong className="font-mono text-on-surface">
                          {formatCurrency(
                            Math.max(Number(quote.final_payable || 0) - initialTenderTotal, 0),
                          )}
                        </strong>
                      </div>
                      <div className="p-space-sm rounded-lg bg-surface-container-low text-on-surface-variant font-body-sm text-body-sm">
                        Server-calculated total:{" "}
                        {quote.final_payable == null
                          ? "amount pending"
                          : formatCurrency(quote.final_payable)}
                        . Enter the full total for settlement, or a smaller amount for an advance.
                      </div>
                    </div>
                    {finalizeError && (
                      <div role="alert" className="p-space-sm rounded-lg bg-error-container text-on-error-container font-body-sm text-body-sm">
                        {finalizeError}
                      </div>
                    )}
                    <button
                      type="button"
                      onClick={finalizeSale}
                      disabled={
                        finalizing ||
                        !quoteIsFresh ||
                        !quote.finalization_enabled ||
                        quoteHasIssues ||
                        cartIssues.length > 0 ||
                        !customer?.id ||
                        !salesExecutiveId ||
                        initialTenderTotal <= 0 ||
                        initialTenderTotal > Number(quote.final_payable || 0)
                      }
                      className="w-full py-3 px-space-lg rounded-xl bg-primary hover:bg-on-surface text-on-primary font-headline-md text-body-lg font-bold flex items-center justify-center gap-space-xs shadow-sm"
                    >
                      <span className="material-symbols-outlined text-[18px]">
                        {quote.finalization_enabled ? "payments" : "lock"}
                      </span>
                      <span>
                        {finalizing
                          ? "Finalizing sale…"
                          : quote.finalization_enabled
                            ? initialTenderTotal >= Number(quote.final_payable || 0)
                              ? `Collect ${formatCurrency(initialTenderTotal)} & issue invoice`
                              : `Record advance ${formatCurrency(initialTenderTotal)} & issue invoice`
                            : "Finalization disabled until client settings"}
                      </span>
                    </button>
                  </div>
                )}

                {invoice && (
                  <section className="bg-surface-container-lowest p-space-md rounded-xl shadow-sm flex flex-col gap-space-sm" aria-label="Finalized invoice">
                    <div className="p-space-md rounded-xl bg-surface-container-low flex flex-col gap-space-sm">
                      <div className="flex items-start justify-between gap-space-sm flex-wrap">
                        <div className="flex items-start gap-space-sm">
                          <div className={`w-10 h-10 rounded-xl flex items-center justify-center shrink-0 shadow-sm ${invoice.is_cancelled ? "bg-error-container text-error" : "bg-tertiary-container text-tertiary-fixed-dim"}`}>
                            <span className="material-symbols-outlined text-[22px]">
                              {invoice.is_cancelled ? "cancel" : "verified"}
                            </span>
                          </div>
                          <div className="flex flex-col gap-0.5">
                            <div className="flex items-center gap-space-xs flex-wrap">
                              <span className={`font-label-sm text-label-sm uppercase font-semibold px-2 py-0.5 rounded-full ${invoice.is_cancelled ? "bg-error-container text-on-error-container" : "bg-tertiary-container text-tertiary-fixed-dim"}`}>
                                {invoice.is_cancelled ? "Cancelled · stock reversed" : invoice.status === "paid" ? "Paid · invoice issued" : "Advance received · balance due"}
                              </span>
                              {invoice.refund_pending_status === "refund_pending" && (
                                <span className="font-label-sm text-label-sm uppercase font-semibold px-2 py-0.5 rounded-full bg-error-container text-on-error-container">
                                  Refund pending · {formatCurrency(invoice.refund_pending_amount)}
                                </span>
                              )}
                              {invoice.refund_pending_status === "refund_complete" && (
                                <span className="font-label-sm text-label-sm uppercase font-semibold px-2 py-0.5 rounded-full bg-secondary-fixed text-on-secondary-fixed">
                                  Refund complete
                                </span>
                              )}
                            </div>
                            <div className="font-headline-md text-headline-md font-bold text-on-surface">
                              {invoice.invoice_number}
                            </div>
                          </div>
                        </div>
                        {finalizedOrderId && (
                          <button
                            type="button"
                            onClick={() => navigate(`/orders/${finalizedOrderId}`)}
                            className="h-8 px-space-sm rounded-lg bg-secondary text-on-secondary font-label-sm text-label-sm font-semibold"
                          >
                            Open fulfillment order #{finalizedOrderId}
                          </button>
                        )}
                      </div>
                      {invoice.is_cancelled && invoice.cancellation && (
                        <div className="p-space-sm rounded-lg bg-surface-container-lowest font-body-sm text-body-sm text-on-surface-variant">
                          Cancelled {formatOrderDate(invoice.cancellation.cancelled_at, true)} · {reasonLabel(invoice.cancellation.reason, CANCELLATION_REASONS)}
                          {invoice.cancellation.reference ? ` · Ref ${invoice.cancellation.reference}` : ""}
                          <span className="block mt-0.5">
                            Cancellation reverses stock only; recorded refunds are posted separately.
                          </span>
                        </div>
                      )}
                    </div>
                    <div className="flex flex-wrap justify-between gap-space-sm font-body-sm text-body-sm text-on-surface-variant">
                      <span>Customer: <strong className="text-on-surface">{invoice.customer?.name}</strong></span>
                      <span>Branch: <strong className="text-on-surface">{invoice.branch?.code}</strong></span>
                      <span>Sales executive: <strong className="text-on-surface">{invoice.sales_executive?.name}</strong></span>
                      <span>Operator: <strong className="text-on-surface">{invoice.operator?.name}</strong></span>
                    </div>
                    <div className="flex flex-col gap-1">
                      {invoice.lines.map((line) => {
                        const returnable = Number(line.returnable_quantity || 0);
                        return (
                          <div key={line.id} className="p-space-sm rounded-lg bg-surface-container-low flex items-center justify-between gap-space-sm font-body-sm text-body-sm">
                            <div className="flex flex-col gap-0.5 min-w-0">
                              <span>
                                {line.product_name || line.name}
                                {line.variant_name ? ` · ${line.variant_name}` : ""} · {line.quantity} × {formatCurrency(line.unit_price)}
                              </span>
                              <div className="flex items-center gap-space-xs font-label-sm text-label-sm">
                                <span className={`px-1.5 py-0.5 rounded-full ${returnable > 0 ? "bg-secondary-fixed text-on-secondary-fixed" : "bg-surface-container-highest text-on-surface-variant"}`}>
                                  {returnable > 0 ? `${returnable} returnable` : "No returns remaining"}
                                </span>
                                <span className="text-on-surface-variant">
                                  {line.returned_quantity || 0} returned
                                </span>
                              </div>
                            </div>
                            <strong className="font-mono text-on-surface whitespace-nowrap">{formatCurrency(line.line_total)}</strong>
                          </div>
                        );
                      })}
                    </div>
                    <div className="p-space-sm rounded-lg bg-surface-container-low flex flex-col gap-1 font-body-md text-body-md">
                      <div className="flex justify-between"><span>Taxable value</span><strong>{formatCurrency(invoice.taxable_subtotal)}</strong></div>
                      <div className="flex justify-between"><span>GST</span><strong>{formatCurrency(invoice.gst_amount)}</strong></div>
                      <div className="flex justify-between font-semibold text-on-surface"><span>Invoice total</span><strong>{formatCurrency(invoice.total)}</strong></div>
                      <div className="flex justify-between"><span>Paid</span><strong className="text-tertiary-container">{formatCurrency(invoice.paid)}</strong></div>
                      <div className="flex justify-between"><span>Balance due</span><strong className={Number(invoice.balance) > 0 && !invoice.is_cancelled ? "text-error" : "text-tertiary-container"}>{formatCurrency(invoice.balance)}</strong></div>
                      <div className="flex justify-between"><span>Recorded refunds</span><strong>{formatCurrency(invoice.refunded_amount)}</strong></div>
                      {invoice.is_cancelled && (
                        <div className="flex justify-between">
                          <span>Refund pending</span>
                          <strong className={numeric(invoice.refund_pending_amount) > 0 ? "text-error" : "text-tertiary-container"}>
                            {formatCurrency(invoice.refund_pending_amount)}
                          </strong>
                        </div>
                      )}
                      <div className="flex justify-between"><span>Invoice status</span><strong className="capitalize">{invoice.status.replaceAll("_", " ")}</strong></div>
                    </div>
                    <div className="flex flex-col gap-space-xs">
                      <div className="flex items-center justify-between">
                        <h4 className="font-label-md text-label-md font-semibold text-on-surface mb-0">
                          Payment History
                        </h4>
                        <span className="px-space-xs py-0.5 rounded-full bg-secondary-fixed text-on-secondary-fixed font-label-sm text-label-sm">
                          {invoice.payments?.length || 0} tenders
                        </span>
                      </div>
                      {(invoice.payments || []).map((payment, index) => (
                        <div
                          key={payment.id}
                          className="p-space-sm rounded-lg bg-surface-container-low flex items-center justify-between gap-space-sm font-body-sm text-body-sm"
                        >
                          <span>
                            {index + 1}. {paymentMethodLabel(payment.method)}
                            {payment.reference ? ` · Ref ${payment.reference}` : ""}
                          </span>
                          <strong className="font-mono text-on-surface">{formatCurrency(payment.amount)}</strong>
                        </div>
                      ))}
                    </div>
                    {invoice.is_cancelled && numeric(invoice.refund_pending_amount) > 0 && (
                      <div className="p-space-md rounded-xl bg-error-container/70 flex flex-col gap-space-sm">
                        <div className="flex items-center gap-space-sm">
                          <span className="material-symbols-outlined text-error text-[20px]">error_outline</span>
                          <div className="flex flex-col">
                            <span className="font-label-sm text-label-sm font-bold uppercase text-on-error-container">
                              Outstanding refund due to customer
                            </span>
                            <span className="font-body-sm text-body-sm text-on-error-container">
                              Cancelled on {formatOrderDate(invoice.cancellation?.cancelled_at, true)} · money not yet returned
                            </span>
                          </div>
                        </div>
                        <div className="grid grid-cols-1 sm:grid-cols-2 gap-space-xs">
                          {(invoice.refund_pending_by_method || []).map((row) => (
                            <div key={row.method} className="p-space-sm rounded-lg bg-surface-container-lowest flex items-center justify-between gap-space-sm">
                              <span className="font-label-md text-label-md text-on-surface-variant">{row.label || paymentMethodLabel(row.method)}</span>
                              <strong className="font-mono text-on-surface">{formatCurrency(row.amount)}</strong>
                            </div>
                          ))}
                        </div>
                      </div>
                    )}
                    <div className="flex flex-col gap-space-xs">
                      <div className="flex items-center justify-between gap-space-sm flex-wrap">
                        <div className="flex items-center gap-space-sm">
                          <h4 className="font-label-md text-label-md font-semibold text-on-surface mb-0">
                            Refund History
                          </h4>
                          <span className="px-space-xs py-0.5 rounded-full bg-secondary-fixed text-on-secondary-fixed font-label-sm text-label-sm">
                            {invoice.refunds?.length || 0} batches
                          </span>
                        </div>
                        <span className="font-label-sm text-label-sm text-on-surface-variant uppercase">
                          {formatCurrency(invoice.refunded_amount)} recorded
                        </span>
                      </div>
                      {(invoice.refunds || []).length === 0 ? (
                        <div className="p-space-sm rounded-lg bg-surface-container-low font-body-sm text-body-sm text-on-surface-variant">
                          No money has been refunded for this invoice yet.
                        </div>
                      ) : (
                        invoice.refunds.map((batch) => (
                          <div key={batch.id} className="p-space-sm rounded-lg bg-surface-container-low flex flex-col gap-space-xs">
                            <div className="flex items-center justify-between gap-space-sm flex-wrap">
                              <span className="font-label-md text-label-md font-semibold text-on-surface">
                                {reasonLabel(batch.reason, REFUND_REASONS)} · {formatOrderDate(batch.refunded_at, true)}
                              </span>
                              <strong className="font-mono text-on-surface">{formatCurrency(batch.amount)}</strong>
                            </div>
                            <div className="font-body-sm text-body-sm text-on-surface-variant">
                              {batch.reference ? `Ref ${batch.reference} · ` : ""}
                              Recorded by {batch.actor?.full_name || batch.actor?.email || "staff"}
                            </div>
                            <div className="flex flex-col gap-1">
                              {(batch.tenders || []).map((tender) => (
                                <div key={tender.id} className="p-2 rounded-lg bg-surface-container-lowest flex items-center justify-between gap-space-sm">
                                  <span className="font-body-sm text-body-sm text-on-surface-variant">
                                    {paymentMethodLabel(tender.method)}
                                    {tender.reference ? ` · Ref ${tender.reference}` : ""}
                                  </span>
                                  <strong className="font-mono text-on-surface">{formatCurrency(tender.amount)}</strong>
                                </div>
                              ))}
                            </div>
                            {batch.note && (
                              <p className="font-body-sm text-body-sm text-on-surface-variant mb-0">{batch.note}</p>
                            )}
                          </div>
                        ))
                      )}
                    </div>
                    <div className="flex flex-col gap-space-xs">
                      <div className="flex items-center justify-between gap-space-sm flex-wrap">
                        <div className="flex items-center gap-space-sm">
                          <h4 className="font-label-md text-label-md font-semibold text-on-surface mb-0">
                            Customer Returns
                          </h4>
                          <span className="px-space-xs py-0.5 rounded-full bg-secondary-fixed text-on-secondary-fixed font-label-sm text-label-sm">
                            {invoiceReturns.length} recorded
                          </span>
                        </div>
                        <button
                          type="button"
                          onClick={openReturnForm}
                          disabled={!canRecordReturn || invoice.is_cancelled}
                          className="h-9 px-space-md rounded-lg bg-secondary text-on-secondary font-label-md text-label-md font-semibold inline-flex items-center gap-1.5"
                          title={
                            !canRecordReturn
                              ? "Only Shop Managers and Super Admin can record returns"
                              : invoice.is_cancelled
                                ? "Stock was already reversed by the cancellation"
                                : "Record a return against an invoice line"
                          }
                        >
                          <span className="material-symbols-outlined text-[18px]">assignment_return</span>
                          Record Return
                        </button>
                      </div>
                      {!canRecordReturn && (
                        <p className="font-body-sm text-body-sm text-on-surface-variant mb-0">
                          Return records are read-only for your role. A Shop Manager or Super Admin must record the return.
                        </p>
                      )}
                      {canRecordReturn && invoice.is_cancelled && (
                        <p className="font-body-sm text-body-sm text-on-surface-variant mb-0">
                          Returns are closed after cancellation; stock was reversed with the cancellation record.
                        </p>
                      )}
                      {invoiceReturns.length === 0 ? (
                        <div className="p-space-sm rounded-lg bg-surface-container-low font-body-sm text-body-sm text-on-surface-variant">
                          No returns have been recorded against this invoice.
                        </div>
                      ) : (
                        invoiceReturns.map((entry) => (
                          <button
                            key={entry.id}
                            type="button"
                            onClick={() => openReturnDetails(entry)}
                            className="w-full p-space-sm rounded-lg bg-surface-container-low flex items-center justify-between gap-space-sm text-left hover:bg-surface-container transition-colors"
                          >
                            <span className="flex flex-col gap-0.5 min-w-0">
                              <span className="font-semibold text-on-surface">
                                {returnDisplayId(entry)} · {entry.product_name}
                                {entry.variant_name ? ` · ${entry.variant_name}` : ""}
                              </span>
                              <span className="font-label-sm text-label-sm text-on-surface-variant">
                                {entry.quantity} unit{entry.quantity === 1 ? "" : "s"} · {entry.reason.replaceAll("_", " ")} · {entry.condition.replaceAll("_", " ")}
                              </span>
                            </span>
                            <span className="material-symbols-outlined text-[18px] text-secondary shrink-0">chevron_right</span>
                          </button>
                        ))
                      )}
                    </div>
                    {Number(invoice.balance) > 0 && !invoice.is_cancelled ? (
                      <div className="p-space-md rounded-xl bg-surface-container-low flex flex-col gap-space-sm">
                        <div className="flex items-center justify-between gap-space-xs">
                          <h4 className="font-headline-md text-headline-md text-on-surface mb-0">
                            Collect Remaining Balance
                          </h4>
                          <span className="px-space-xs py-0.5 rounded-full bg-secondary-fixed text-on-secondary-fixed font-label-sm text-label-sm">
                            Same invoice
                          </span>
                        </div>
                        <div className="p-space-sm rounded-lg bg-error-container/70 flex items-center justify-between gap-space-sm">
                          <span className="font-label-sm text-label-sm uppercase tracking-wider text-on-error-container font-semibold">
                            Amount due now
                          </span>
                          <strong className="font-headline-md text-headline-md text-error">
                            {formatCurrency(invoice.balance)}
                          </strong>
                        </div>
                        {balanceTenders.map((tender, index) => (
                          <div
                            key={`balance-tender-${index}`}
                            className="p-space-sm rounded-lg bg-surface-container-lowest flex flex-col gap-space-xs"
                          >
                            <div className="flex items-center justify-between">
                              <span className="font-label-sm text-label-sm text-on-surface-variant">
                                Balance tender {index + 1}
                              </span>
                              {balanceTenders.length > 1 && (
                                <button
                                  type="button"
                                  aria-label={`Remove balance tender ${index + 1}`}
                                  onClick={() => {
                                    setBalanceTenders((current) =>
                                      current.filter((_, itemIndex) => itemIndex !== index),
                                    );
                                    setBalanceRetryUuid("");
                                  }}
                                  className="text-error bg-transparent font-label-sm text-label-sm"
                                >
                                  Remove
                                </button>
                              )}
                            </div>
                            <div className="grid grid-cols-1 sm:grid-cols-2 gap-space-xs">
                              <label className="font-label-sm text-label-sm text-on-surface-variant">
                                Payment mode
                                <select
                                  aria-label={`Balance tender ${index + 1} payment mode`}
                                  value={tender.method}
                                  onChange={(event) =>
                                    updateTenders(
                                      setBalanceTenders,
                                      index,
                                      "method",
                                      event.target.value,
                                      true,
                                    )
                                  }
                                  disabled={collectingBalance}
                                  className="mt-1 h-10 w-full px-space-md rounded-lg bg-surface-container-low text-on-surface font-body-md text-body-md"
                                >
                                  {(invoice.rules_snapshot?.payment_methods || []).map((method) => (
                                    <option key={method} value={method}>
                                      {paymentMethodLabel(method)}
                                    </option>
                                  ))}
                                </select>
                              </label>
                              <label className="font-label-sm text-label-sm text-on-surface-variant">
                                Amount
                                <input
                                  aria-label={`Balance tender ${index + 1} amount`}
                                  type="number"
                                  min="0"
                                  step="0.01"
                                  inputMode="decimal"
                                  value={tender.amount}
                                  onChange={(event) =>
                                    updateTenders(
                                      setBalanceTenders,
                                      index,
                                      "amount",
                                      event.target.value,
                                      true,
                                    )
                                  }
                                  disabled={collectingBalance}
                                  className="mt-1 h-10 w-full px-space-md rounded-lg bg-surface-container-low text-on-surface font-body-md text-body-md"
                                />
                              </label>
                            </div>
                            {invoice.rules_snapshot?.payment_reference_required?.includes(tender.method) && (
                              <label className="font-label-sm text-label-sm text-on-surface-variant">
                                Payment reference · required
                                <input
                                  aria-label={`Balance tender ${index + 1} payment reference`}
                                  value={tender.reference}
                                  onChange={(event) =>
                                    updateTenders(
                                      setBalanceTenders,
                                      index,
                                      "reference",
                                      event.target.value,
                                      true,
                                    )
                                  }
                                  disabled={collectingBalance}
                                  maxLength={120}
                                  className="mt-1 h-10 w-full px-space-md rounded-lg bg-surface-container-low text-on-surface font-body-md text-body-md"
                                />
                              </label>
                            )}
                          </div>
                        ))}
                        <button
                          type="button"
                          onClick={() => {
                            const methods = invoice.rules_snapshot?.payment_methods || [];
                            const method =
                              methods.find(
                                (candidate) =>
                                  !balanceTenders.some((tender) => tender.method === candidate),
                              ) || methods[0] || "cash";
                            setBalanceTenders((current) => [...current, newTender(method)]);
                            setBalanceRetryUuid("");
                          }}
                          disabled={collectingBalance}
                          className="h-9 rounded-lg bg-surface-container text-on-surface font-label-md text-label-md"
                        >
                          + Add balance tender
                        </button>
                        <div className="flex items-center justify-between font-label-md text-label-md">
                          <span>Collection total</span>
                          <strong>{formatCurrency(balanceTenderTotal)}</strong>
                        </div>
                        {balanceTenderTotal > Number(invoice.balance) && (
                          <div role="alert" className="font-body-sm text-body-sm text-error">
                            Collection cannot exceed the invoice balance.
                          </div>
                        )}
                        <button
                          type="button"
                          onClick={collectBalance}
                          disabled={
                            collectingBalance ||
                            balanceTenderTotal <= 0 ||
                            balanceTenderTotal > Number(invoice.balance)
                          }
                          className="w-full h-11 rounded-xl bg-primary hover:bg-inverse-surface text-on-primary font-label-md text-label-md font-semibold"
                        >
                          {collectingBalance
                            ? "Collecting balance…"
                            : `Collect ${formatCurrency(balanceTenderTotal)} balance`}
                        </button>
                      </div>
                    ) : invoice.is_cancelled ? (
                      <div className="p-space-md rounded-xl bg-error-container/60 flex items-center gap-space-sm">
                        <span className="material-symbols-outlined text-error text-[20px]">block</span>
                        <div className="flex flex-col">
                          <span className="font-label-sm text-label-sm uppercase font-bold text-on-error-container">
                            Balance collection closed
                          </span>
                          <span className="font-body-sm text-body-sm text-on-error-container">
                            {numeric(invoice.cancellation?.outstanding_at_cancellation) > 0
                              ? `${formatCurrency(invoice.cancellation.outstanding_at_cancellation)} was outstanding at cancellation and was never collected.`
                              : "Cancelled invoice · no further payment can be collected."}
                          </span>
                        </div>
                      </div>
                    ) : (
                      <div className="p-space-sm rounded-lg bg-tertiary-container/10 text-tertiary-container font-label-md text-label-md font-semibold">
                        Invoice fully settled · balance ₹0.00
                      </div>
                    )}
                    <div className="p-space-sm rounded-xl bg-surface-container-low flex flex-col gap-space-sm">
                      <div className="flex flex-wrap items-center justify-between gap-space-sm">
                        <div className="flex flex-wrap items-center gap-space-xs">
                          <button
                            type="button"
                            onClick={openCancelDialog}
                            disabled={!canManageReversals || invoice.is_cancelled || cancelSaving || refundSaving}
                            className="h-9 px-space-md rounded-lg bg-surface-container-lowest hover:bg-error-container text-on-surface hover:text-on-error-container font-label-md text-label-md font-semibold inline-flex items-center gap-1.5 shadow-sm"
                            title={
                              !canManageReversals
                                ? "Only Shop Managers and Super Admin can cancel invoices"
                                : invoice.is_cancelled
                                  ? "This invoice is already cancelled"
                                  : "Cancel the invoice and reverse eligible stock"
                            }
                          >
                            <span className="material-symbols-outlined text-[17px]">cancel</span>
                            Cancel Invoice
                          </button>
                          <button
                            type="button"
                            onClick={openRefundDialog}
                            disabled={!canManageReversals || remainingRefundable <= 0 || refundSaving || cancelSaving}
                            className="h-9 px-space-md rounded-lg bg-secondary hover:bg-on-secondary-container text-on-secondary font-label-md text-label-md font-semibold inline-flex items-center gap-1.5 shadow-sm"
                            title={
                              !canManageReversals
                                ? "Only Shop Managers and Super Admin can record refunds"
                                : remainingRefundable <= 0
                                  ? "No refundable amount remains"
                                  : "Record money returned against the original tender modes"
                            }
                          >
                            <span className="material-symbols-outlined text-[17px]">payback</span>
                            Issue Refund
                            {remainingRefundable > 0 && ` · ${formatCurrency(remainingRefundable)}`}
                          </button>
                        </div>
                        <div className="flex flex-wrap items-center gap-space-xs">
                          <button
                            type="button"
                            onClick={refreshInvoice}
                            disabled={refreshingInvoice}
                            className="h-9 px-space-md rounded-lg bg-surface-container-lowest hover:bg-surface-container-high text-on-surface font-label-md text-label-md inline-flex items-center gap-1.5"
                          >
                            <span className="material-symbols-outlined text-[17px]">refresh</span>
                            {refreshingInvoice ? "Refreshing…" : "Refresh invoice"}
                          </button>
                          <button
                            type="button"
                            onClick={startNewSale}
                            className="h-9 px-space-md rounded-lg bg-primary hover:bg-inverse-surface text-on-primary font-label-md text-label-md inline-flex items-center gap-1.5"
                          >
                            <span className="material-symbols-outlined text-[17px]">add_circle</span>
                            Start new sale
                          </button>
                        </div>
                      </div>
                      {!canManageReversals && (
                        <p className="font-body-sm text-body-sm text-on-surface-variant mb-0">
                          Cancellation and refund records are manager-only. Your role has read-only access.
                        </p>
                      )}
                    </div>
                    {(finalizeError || invoiceActionError) && (
                      <div role="alert" className="p-space-sm rounded-lg bg-error-container text-on-error-container font-body-sm text-body-sm">
                        {invoiceActionError || finalizeError}
                      </div>
                    )}
                  </section>
                )}
                {!invoice && (
                  <p className="font-body-sm text-body-sm text-on-surface-variant text-center mb-0">
                    Finalization rechecks branch stock and commits the invoice, payment and stock movement atomically.
                  </p>
                )}
              </div>
            </div>
          </div>
        </div>

        {customerOpen && (
          <div className="fixed inset-0 z-50 flex items-center justify-center p-space-md bg-inverse-surface/40 backdrop-blur-md">
            <div
              role="dialog"
              aria-modal="true"
              aria-labelledby="customer-dialog-title"
              className="w-full max-w-[860px] max-h-[92vh] flex flex-col bg-surface-container-lowest rounded-xl shadow-2xl overflow-hidden"
            >
              <div className="px-space-lg py-space-md bg-surface-container-low flex items-start justify-between gap-space-md">
                <div className="flex items-start gap-space-md">
                  <div className="w-10 h-10 rounded-xl bg-primary flex items-center justify-center text-on-primary shrink-0 shadow-sm mt-0.5">
                    <span className="material-symbols-outlined text-[22px]">person_search</span>
                  </div>
                  <div className="flex flex-col gap-0.5">
                    <div className="flex items-center gap-space-sm flex-wrap">
                      <h1
                        id="customer-dialog-title"
                        className="font-headline-md text-headline-md text-on-surface font-semibold tracking-tight mb-0"
                      >
                        Select or register customer for POS sale
                      </h1>
                      <span className="px-space-xs py-0.5 rounded-full bg-secondary-fixed text-on-secondary-fixed font-label-sm text-label-sm">
                        Chain-wide lookup
                      </span>
                    </div>
                    <p className="font-body-sm text-body-sm text-on-surface-variant max-w-xl mb-0">
                      Search by name or mobile. Customer origin never changes the cashier’s
                      authorized selling branch.
                    </p>
                  </div>
                </div>
                <button
                  type="button"
                  aria-label="Close customer dialog"
                  onClick={() => setCustomerOpen(false)}
                  className="w-8 h-8 rounded-lg bg-surface hover:bg-surface-container-high text-on-surface flex items-center justify-center transition-colors shrink-0"
                >
                  <span className="material-symbols-outlined text-[20px]">close</span>
                </button>
              </div>

              <div className="px-space-lg pt-space-md pb-space-xs flex items-center justify-between gap-space-sm bg-surface-container-lowest">
                <div className="flex p-1 bg-surface-container rounded-xl">
                  <button
                    type="button"
                    onClick={() => setCustomerMode("search")}
                    className={`px-space-md py-1.5 rounded-lg font-label-md text-label-md font-semibold flex items-center gap-2 ${
                      customerMode === "search"
                        ? "bg-surface-container-lowest text-on-surface shadow-sm"
                        : "text-on-surface-variant hover:text-on-surface bg-transparent"
                    }`}
                  >
                    <span className="material-symbols-outlined text-[18px] text-secondary">
                      manage_search
                    </span>
                    Existing customer search
                  </button>
                  <button
                    type="button"
                    onClick={() => setCustomerMode("register")}
                    className={`px-space-md py-1.5 rounded-lg font-label-md text-label-md font-semibold flex items-center gap-2 ${
                      customerMode === "register"
                        ? "bg-surface-container-lowest text-on-surface shadow-sm"
                        : "text-on-surface-variant hover:text-on-surface bg-transparent"
                    }`}
                  >
                    <span className="material-symbols-outlined text-[18px]">person_add</span>
                    Quick register
                  </button>
                </div>
                <span className="hidden sm:flex items-center gap-space-xs font-label-sm text-label-sm text-on-surface-variant">
                  <span className="w-2 h-2 rounded-full bg-tertiary-fixed-dim animate-pulse" />
                  Selling branch {sellingBranchCode || "—"}
                </span>
              </div>

              {customerMode === "search" ? (
                <div className="px-space-lg py-space-md flex flex-col gap-space-md overflow-y-auto">
                  <div className="relative w-full">
                    <span className="material-symbols-outlined absolute left-3.5 top-1/2 -translate-y-1/2 text-secondary text-[22px]">
                      search
                    </span>
                    <input
                      aria-label="Search customers"
                      className="w-full h-12 pl-12 pr-4 rounded-xl bg-surface-container-low text-on-surface font-body-lg text-body-lg focus:outline-none focus:ring-2 focus:ring-secondary"
                      placeholder="Search by customer name or mobile number..."
                      value={customerQuery}
                      onChange={(event) => setCustomerQuery(event.target.value)}
                    />
                  </div>

                  <div className="flex items-center justify-between">
                    <span className="font-label-sm text-label-sm text-on-surface-variant font-semibold tracking-wide uppercase">
                      {customers.length} matching customer{customers.length === 1 ? "" : "s"}
                    </span>
                    <span className="font-body-sm text-body-sm text-outline">
                      {customerLoading ? "Searching…" : "Sorted by name"}
                    </span>
                  </div>

                  {customerError && (
                    <div className="p-space-sm rounded-lg bg-error-container text-on-error-container font-body-sm text-body-sm">
                      {customerError}
                    </div>
                  )}

                  <div className="flex flex-col gap-space-sm">
                    {customers.length === 0 && !customerLoading && (
                      <div className="p-space-md rounded-xl bg-surface-container-low text-on-surface-variant font-body-md text-body-md">
                        No customers matched. Quick register can create one after duplicate
                        review.
                      </div>
                    )}
                    {customers.map((row) => (
                      <div
                        key={row.id}
                        className="p-space-md rounded-xl bg-surface-container-lowest hover:bg-surface-container-low transition-all duration-200 shadow-sm flex flex-col md:flex-row md:items-center justify-between gap-space-sm"
                      >
                        <div className="flex items-start gap-space-md">
                          <div className="w-11 h-11 rounded-xl bg-surface-container-high flex items-center justify-center text-on-surface-variant font-label-md text-label-md font-semibold shrink-0">
                            {initials(row.name)}
                          </div>
                          <div className="flex flex-col">
                            <div className="flex items-center gap-space-sm flex-wrap">
                              <span className="font-headline-md text-headline-md text-on-surface font-semibold">
                                {row.name}
                              </span>
                              <span className="font-label-sm text-label-sm px-2 py-0.5 rounded bg-surface-container font-mono text-on-surface-variant">
                                #{row.id}
                              </span>
                              <span className="font-label-sm text-label-sm px-2 py-0.5 rounded-full bg-secondary-fixed text-on-secondary-fixed">
                                Origin {row.originating_branch_code || row.originating_branch?.code || "—"}
                              </span>
                            </div>
                            <div className="flex items-center gap-space-md mt-1 font-body-sm text-body-sm text-on-surface-variant flex-wrap">
                              <span className="flex items-center gap-1 font-semibold text-on-surface">
                                <span className="material-symbols-outlined text-[15px] text-secondary">
                                  phone_iphone
                                </span>
                                {row.phone}
                              </span>
                              {row.email && <span>• {row.email}</span>}
                            </div>
                          </div>
                        </div>
                        <button
                          type="button"
                          onClick={() => selectCustomer(row)}
                          className="h-10 px-space-md rounded-lg bg-secondary hover:bg-on-secondary-container text-on-secondary font-label-md text-label-md font-semibold flex items-center gap-2 shadow-sm shrink-0"
                        >
                          <span>Select customer</span>
                          <span className="material-symbols-outlined text-[18px]">arrow_forward</span>
                        </button>
                      </div>
                    ))}
                  </div>
                </div>
              ) : (
                <form
                  onSubmit={submitRegistration}
                  className="px-space-lg py-space-md grid grid-cols-1 md:grid-cols-12 gap-space-md overflow-y-auto"
                >
                  <div className="md:col-span-12 flex items-center gap-2 p-space-sm rounded-lg bg-surface-container-low">
                    <span className="material-symbols-outlined text-secondary text-[20px]">bolt</span>
                    <span className="font-label-md text-label-md font-semibold text-on-surface">
                      Express customer creation with duplicate check
                    </span>
                    <span className="font-body-sm text-body-sm text-on-surface-variant">
                      {isSuperAdmin
                        ? "Choose the customer's originating branch; selling branch is selected separately."
                        : `Origins at your assigned branch ${assignedBranchCode || "—"}.`}
                    </span>
                  </div>

                  <div className="md:col-span-6 flex flex-col gap-1.5">
                    <label className="font-label-sm text-label-sm font-semibold text-on-surface uppercase tracking-wider">
                      Customer full name *
                    </label>
                    <input
                      className="h-10 px-3 rounded-lg bg-surface-container-lowest text-on-surface font-body-md text-body-md focus:outline-none focus:ring-2 focus:ring-secondary"
                      placeholder="Enter full name"
                      value={registerForm.name}
                      onChange={(event) => updateRegisterField("name", event.target.value)}
                    />
                    {registerErrors.name && (
                      <span className="font-body-sm text-body-sm text-error">{registerErrors.name}</span>
                    )}
                  </div>

                  <div className="md:col-span-6 flex flex-col gap-1.5">
                    <label className="font-label-sm text-label-sm font-semibold text-on-surface uppercase tracking-wider">
                      Mobile number *
                    </label>
                    <input
                      className="w-full h-10 px-3 rounded-lg bg-surface-container-lowest text-on-surface font-body-md text-body-md focus:outline-none focus:ring-2 focus:ring-secondary"
                      placeholder="10-digit mobile number"
                      value={registerForm.phone}
                      onChange={(event) => updateRegisterField("phone", event.target.value)}
                    />
                    {registerErrors.phone && (
                      <span className="font-body-sm text-body-sm text-error">{registerErrors.phone}</span>
                    )}
                  </div>

                  <div className="md:col-span-6 flex flex-col gap-1.5">
                    <label className="font-label-sm text-label-sm font-semibold text-on-surface uppercase tracking-wider">
                      Email address
                    </label>
                    <input
                      className="h-10 px-3 rounded-lg bg-surface-container-lowest text-on-surface font-body-md text-body-md focus:outline-none focus:ring-2 focus:ring-secondary"
                      placeholder="patient@example.com"
                      value={registerForm.email}
                      onChange={(event) => updateRegisterField("email", event.target.value)}
                    />
                    {registerErrors.email && (
                      <span className="font-body-sm text-body-sm text-error">{registerErrors.email}</span>
                    )}
                  </div>

                  <div className="md:col-span-6 flex flex-col gap-1.5">
                    <label className="font-label-sm text-label-sm font-semibold text-on-surface uppercase tracking-wider">
                      Address
                    </label>
                    <input
                      className="h-10 px-3 rounded-lg bg-surface-container-lowest text-on-surface font-body-md text-body-md focus:outline-none focus:ring-2 focus:ring-secondary"
                      placeholder="Optional address"
                      value={registerForm.address}
                      onChange={(event) => updateRegisterField("address", event.target.value)}
                    />
                  </div>

                  {isSuperAdmin && (
                    <div className="md:col-span-12 flex flex-col gap-1.5">
                      <label className="font-label-sm text-label-sm font-semibold text-on-surface uppercase tracking-wider">
                        Originating branch *
                      </label>
                      <select
                        className="h-10 px-3 rounded-lg bg-surface-container-lowest text-on-surface font-body-md text-body-md focus:outline-none focus:ring-2 focus:ring-secondary"
                        value={registerForm.branch}
                        onChange={(event) => updateRegisterField("branch", event.target.value)}
                      >
                        <option value="">Choose a branch…</option>
                        {branches.map((branch) => (
                          <option key={branch.id} value={branch.code}>
                            {branch.code} · {branch.name}
                          </option>
                        ))}
                      </select>
                      {registerErrors.branch && (
                        <span className="font-body-sm text-body-sm text-error">{registerErrors.branch}</span>
                      )}
                    </div>
                  )}

                  {duplicates.checked && (
                    <div className="md:col-span-12 p-space-md rounded-xl bg-surface-container-low flex flex-col gap-space-sm">
                      <span className="font-label-sm text-label-sm uppercase tracking-wider text-on-surface-variant font-semibold">
                        Duplicate review
                      </span>
                      {duplicates.exact.map((match) => (
                        <div
                          key={`exact-${match.id}`}
                          className="flex flex-col sm:flex-row sm:items-center justify-between gap-space-sm p-space-sm rounded-lg bg-error-container text-on-error-container"
                        >
                          <span className="font-body-sm text-body-sm">
                            Exact mobile match: {match.name} · {match.phone} · origin {match.originating_branch}
                          </span>
                          <button
                            type="button"
                            onClick={() => selectCustomer(match)}
                            className="h-8 px-space-md rounded-lg bg-surface-container-lowest text-on-surface font-label-sm text-label-sm"
                          >
                            Use existing customer
                          </button>
                        </div>
                      ))}
                      {duplicates.possible.map((match) => (
                        <div
                          key={`possible-${match.id}`}
                          className="flex flex-col sm:flex-row sm:items-center justify-between gap-space-sm p-space-sm rounded-lg bg-surface-container text-on-surface"
                        >
                          <span className="font-body-sm text-body-sm">
                            Possible match: {match.name} · {match.phone} · origin {match.originating_branch}
                          </span>
                          <button
                            type="button"
                            onClick={() => selectCustomer(match)}
                            className="h-8 px-space-md rounded-lg bg-surface-container-lowest text-secondary font-label-sm text-label-sm"
                          >
                            Use this customer
                          </button>
                        </div>
                      ))}
                      {duplicates.exact.length === 0 && duplicates.possible.length > 0 && (
                        <label className="flex items-center gap-space-xs font-body-sm text-body-sm text-on-surface-variant">
                          <input
                            type="checkbox"
                            checked={duplicates.acknowledged}
                            onChange={(event) =>
                              setDuplicates((current) => ({
                                ...current,
                                acknowledged: event.target.checked,
                              }))
                            }
                            className="accent-secondary w-4 h-4"
                          />
                          I reviewed the possible matches and want to register a new customer.
                        </label>
                      )}
                    </div>
                  )}

                  {registerError && (
                    <div className="md:col-span-12 p-space-sm rounded-lg bg-error-container text-on-error-container font-body-sm text-body-sm">
                      {registerError}
                    </div>
                  )}

                  <div className="md:col-span-12 pt-2 flex items-center justify-end gap-space-md">
                    <button
                      type="button"
                      onClick={() => setCustomerMode("search")}
                      className="h-10 px-4 rounded-lg bg-surface-container text-on-surface font-label-md text-label-md"
                    >
                      Back to search
                    </button>
                    <button
                      type="submit"
                      disabled={registering}
                      className="h-10 px-6 rounded-lg bg-primary hover:bg-on-surface text-on-primary font-label-md text-label-md font-semibold flex items-center gap-2 shadow-sm"
                    >
                      <span className="material-symbols-outlined text-[18px]">how_to_reg</span>
                      <span>{registering ? "Creating…" : "Create & select customer"}</span>
                    </button>
                  </div>
                </form>
              )}

              <div className="px-space-lg py-space-md bg-surface-container-low flex flex-col sm:flex-row items-center justify-between gap-space-md">
                <span className="font-body-sm text-body-sm text-on-surface-variant">
                  Selling branch {sellingBranchCode || "—"} · customer origin is retained for records
                  only.
                </span>
                <button
                  type="button"
                  onClick={() => setCustomerOpen(false)}
                  className="h-9 px-space-md rounded-lg bg-surface-container-lowest hover:bg-surface-container text-on-surface font-label-md text-label-md shadow-sm"
                >
                  Cancel
                </button>
              </div>
            </div>
          </div>
        )}

        {refundOpen && invoice && (
          <div className="fixed inset-0 z-50 flex items-center justify-center p-space-md bg-inverse-surface/40 backdrop-blur-md">
            <div
              role="dialog"
              aria-modal="true"
              aria-labelledby="refund-dialog-title"
              className="w-full max-w-[760px] max-h-[92vh] flex flex-col bg-surface-container-lowest rounded-xl shadow-2xl overflow-hidden"
            >
              <form onSubmit={submitRefund} className="flex flex-col min-h-0">
                <div className="px-space-lg py-space-md bg-surface-container-low flex items-start justify-between gap-space-md">
                  <div className="flex items-start gap-space-md">
                    <div className="w-10 h-10 rounded-xl bg-secondary-fixed text-secondary flex items-center justify-center shrink-0 shadow-sm mt-0.5">
                      <span className="material-symbols-outlined text-[22px]">payback</span>
                    </div>
                    <div className="flex flex-col gap-0.5">
                      <div className="flex items-center gap-space-sm flex-wrap">
                        <h2
                          id="refund-dialog-title"
                          className="font-headline-md text-headline-md text-on-surface font-semibold tracking-tight mb-0"
                        >
                          Issue refund · {invoice.invoice_number}
                        </h2>
                        <span className="font-label-sm text-label-sm uppercase font-semibold px-2 py-0.5 rounded-full bg-secondary-fixed text-on-secondary-fixed">
                          Original tender modes
                        </span>
                      </div>
                      <p className="font-body-sm text-body-sm text-on-surface-variant max-w-xl mb-0">
                        Record the money actually returned. Each mode is capped by its
                        remaining refundable amount from the original sale.
                      </p>
                    </div>
                  </div>
                  <button
                    type="button"
                    aria-label="Close refund dialog"
                    onClick={closeRefundDialog}
                    disabled={refundSaving}
                    className="w-8 h-8 rounded-lg bg-surface hover:bg-surface-container-high text-on-surface flex items-center justify-center shrink-0"
                  >
                    <span className="material-symbols-outlined text-[20px]">close</span>
                  </button>
                </div>

                <div className="px-space-lg py-space-md flex flex-col gap-space-md overflow-y-auto">
                  <div className="grid grid-cols-1 sm:grid-cols-3 gap-space-sm">
                    <div className="p-space-sm rounded-xl bg-surface-container-low flex flex-col">
                      <span className="font-label-sm text-label-sm uppercase font-semibold text-on-surface-variant">
                        Refundable now
                      </span>
                      <strong className="font-numeric-stat text-body-lg text-on-surface">
                        {formatCurrency(remainingRefundable)}
                      </strong>
                    </div>
                    <div className="p-space-sm rounded-xl bg-surface-container-low flex flex-col">
                      <span className="font-label-sm text-label-sm uppercase font-semibold text-on-surface-variant">
                        Originally paid
                      </span>
                      <strong className="font-numeric-stat text-body-lg text-on-surface">
                        {formatCurrency(invoice.paid)}
                      </strong>
                    </div>
                    <div className="p-space-sm rounded-xl bg-error-container/60 flex flex-col">
                      <span className="font-label-sm text-label-sm uppercase font-semibold text-on-error-container">
                        Already refunded
                      </span>
                      <strong className="font-numeric-stat text-body-lg text-on-error-container">
                        {formatCurrency(invoice.refunded_amount)}
                      </strong>
                    </div>
                  </div>

                  <div className="flex flex-col gap-space-xs">
                    <span className="font-label-sm text-label-sm uppercase font-bold text-on-surface-variant">
                      Original payment record
                    </span>
                    {originalPayments.map((payment) => (
                      <div key={payment.id} className="p-2 rounded-lg bg-surface-container-low flex items-center justify-between gap-space-sm">
                        <div className="flex items-center gap-space-sm min-w-0">
                          <span className="material-symbols-outlined text-secondary text-[20px]">
                            {payment.method === "cash" ? "account_balance_wallet" : "credit_card"}
                          </span>
                          <div className="flex flex-col min-w-0">
                            <span className="font-label-md text-label-md font-semibold text-on-surface">
                              {paymentMethodLabel(payment.method)} · {formatCurrency(payment.amount)}
                            </span>
                            <span className="font-mono text-body-sm text-on-surface-variant truncate">
                              {payment.reference ? `Ref ${payment.reference}` : `Payment #${payment.id}`}
                            </span>
                          </div>
                        </div>
                        <strong className="font-mono text-on-surface whitespace-nowrap">
                          {formatCurrency(Math.max(0, numeric(payment.amount) - refundedAgainstPayment(invoice, payment.id)))} left
                        </strong>
                      </div>
                    ))}
                  </div>

                  <div className="flex flex-col gap-space-sm">
                    <div className="flex items-center justify-between gap-space-sm flex-wrap">
                      <span className="font-label-sm text-label-sm uppercase font-bold text-on-surface-variant">
                        Refund tenders
                      </span>
                      <span className="font-body-sm text-body-sm text-on-surface-variant">
                        Partial or full · one line per original tender
                      </span>
                    </div>
                    {refundTenders.map((tender, index) => {
                      const limit = refundLimitForRow(index);
                      return (
                        <div key={`refund-tender-${index}`} className="p-space-md rounded-xl bg-surface-container-low flex flex-col gap-space-xs">
                          <div className="flex items-center justify-between gap-space-sm">
                            <span className="font-label-sm text-label-sm uppercase font-semibold text-on-surface-variant">
                              Refund tender {index + 1} · max {formatCurrency(limit)}
                            </span>
                            {refundTenders.length > 1 && (
                              <button
                                type="button"
                                onClick={() => removeRefundTender(index)}
                                disabled={refundSaving}
                                className="text-error bg-transparent font-label-sm text-label-sm"
                              >
                                Remove
                              </button>
                            )}
                          </div>
                          <div className="grid grid-cols-1 sm:grid-cols-2 gap-space-xs">
                            <label className="font-label-sm text-label-sm text-on-surface-variant">
                              Refund mode
                              <select
                                aria-label={`Refund tender ${index + 1} mode`}
                                value={tender.method}
                                onChange={(event) => updateRefundTender(index, "method", event.target.value)}
                                disabled={refundSaving}
                                className="mt-1 h-10 w-full px-space-md rounded-lg bg-surface-container-lowest text-on-surface font-body-md text-body-md"
                              >
                                {refundMethodOptions.map((option) => (
                                  <option key={option.method} value={option.method}>
                                    {option.label} · {formatCurrency(option.cap)} available
                                  </option>
                                ))}
                              </select>
                            </label>
                            <label className="font-label-sm text-label-sm text-on-surface-variant">
                              Original payment
                              <select
                                aria-label={`Refund tender ${index + 1} original payment`}
                                value={tender.payment}
                                onChange={(event) => updateRefundTender(index, "payment", event.target.value)}
                                disabled={refundSaving}
                                className="mt-1 h-10 w-full px-space-md rounded-lg bg-surface-container-lowest text-on-surface font-body-md text-body-md"
                              >
                                <option value="">Not linked</option>
                                {originalPayments
                                  .filter((payment) => payment.method === tender.method)
                                  .map((payment) => (
                                    <option key={payment.id} value={payment.id}>
                                      #{payment.id} · {formatCurrency(payment.amount)}
                                    </option>
                                  ))}
                              </select>
                            </label>
                          </div>
                          <div className="grid grid-cols-1 sm:grid-cols-2 gap-space-xs">
                            <label className="font-label-sm text-label-sm text-on-surface-variant">
                              Amount
                              <input
                                aria-label={`Refund tender ${index + 1} amount`}
                                type="number"
                                min="0.01"
                                step="0.01"
                                inputMode="decimal"
                                value={tender.amount}
                                onChange={(event) => updateRefundTender(index, "amount", event.target.value)}
                                disabled={refundSaving}
                                className="mt-1 h-10 w-full px-space-md rounded-lg bg-surface-container-lowest text-on-surface font-body-md text-body-md"
                              />
                            </label>
                            {tender.method !== "cash" && (
                              <label className="font-label-sm text-label-sm text-on-surface-variant">
                                Refund reference · required
                                <input
                                  aria-label={`Refund tender ${index + 1} reference`}
                                  value={tender.reference}
                                  onChange={(event) => updateRefundTender(index, "reference", event.target.value)}
                                  disabled={refundSaving}
                                  maxLength={120}
                                  placeholder="UPI/Card refund reference"
                                  className="mt-1 h-10 w-full px-space-md rounded-lg bg-surface-container-lowest text-on-surface font-body-md text-body-md"
                                />
                              </label>
                            )}
                          </div>
                        </div>
                      );
                    })}
                    <button
                      type="button"
                      onClick={addRefundTender}
                      disabled={refundSaving}
                      className="h-9 rounded-lg bg-surface-container text-on-surface font-label-md text-label-md"
                    >
                      + Add another original tender
                    </button>
                    <div className="p-space-sm rounded-lg bg-surface-container-lowest flex items-center justify-between gap-space-sm font-label-md text-label-md">
                      <span>Refund total</span>
                      <strong className="font-mono text-on-surface">{formatCurrency(refundTotal)}</strong>
                    </div>
                    {refundIssues.length > 0 &&
                      refundTenders.some((tender) => String(tender.amount || "").trim() !== "") && (
                      <ul role="alert" className="p-space-sm rounded-lg bg-error-container text-on-error-container font-body-sm text-body-sm flex flex-col gap-0.5 mb-0 pl-5">
                        {refundIssues.map((issue) => <li key={issue}>{issue}</li>)}
                      </ul>
                    )}
                  </div>

                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-space-xs">
                    <label className="font-label-sm text-label-sm text-on-surface-variant">
                      Reason
                      <select
                        aria-label="Refund reason"
                        value={refundReason}
                        onChange={(event) => {
                          setRefundReason(event.target.value);
                          setRefundRetryUuid("");
                        }}
                        disabled={refundSaving}
                        className="mt-1 h-10 w-full px-space-md rounded-lg bg-surface-container-lowest text-on-surface font-body-md text-body-md"
                      >
                        {REFUND_REASONS.map((reason) => (
                          <option key={reason.value} value={reason.value}>{reason.label}</option>
                        ))}
                      </select>
                    </label>
                    <label className="font-label-sm text-label-sm text-on-surface-variant">
                      Reference · optional
                      <input
                        aria-label="Refund reference"
                        value={refundReference}
                        onChange={(event) => {
                          setRefundReference(event.target.value);
                          setRefundRetryUuid("");
                        }}
                        disabled={refundSaving}
                        maxLength={120}
                        className="mt-1 h-10 w-full px-space-md rounded-lg bg-surface-container-lowest text-on-surface font-body-md text-body-md"
                      />
                    </label>
                  </div>
                  <label className="font-label-sm text-label-sm text-on-surface-variant">
                    Note · optional
                    <textarea
                      aria-label="Refund note"
                      rows={2}
                      value={refundNote}
                      onChange={(event) => {
                        setRefundNote(event.target.value);
                        setRefundRetryUuid("");
                      }}
                      disabled={refundSaving}
                      className="mt-1 w-full px-space-md py-2 rounded-lg bg-surface-container-lowest text-on-surface font-body-md text-body-md resize-none"
                    />
                  </label>
                  {refundDialogError && (
                    <div role="alert" className="p-space-sm rounded-lg bg-error-container text-on-error-container font-body-sm text-body-sm">
                      {refundDialogError}
                    </div>
                  )}
                </div>

                <div className="px-space-lg py-space-md bg-surface-container-low flex flex-col sm:flex-row items-center justify-between gap-space-md">
                  <span className="font-body-sm text-body-sm text-on-surface-variant">
                    Cancellation never posts money. This batch records the refund on today’s date.
                  </span>
                  <div className="flex items-center gap-space-sm">
                    <button
                      type="button"
                      onClick={closeRefundDialog}
                      disabled={refundSaving}
                      className="h-10 px-space-md rounded-lg bg-surface-container-lowest hover:bg-surface-container text-on-surface font-label-md text-label-md shadow-sm"
                    >
                      Close
                    </button>
                    <button
                      type="submit"
                      disabled={refundSaving || refundIssues.length > 0}
                      className="h-10 px-space-lg rounded-lg bg-secondary hover:bg-on-secondary-container text-on-secondary font-label-md text-label-md font-semibold inline-flex items-center gap-1.5 shadow-sm"
                    >
                      <span className="material-symbols-outlined text-[18px]">payback</span>
                      {refundSaving ? "Recording…" : `Record ${formatCurrency(refundTotal)} refund`}
                    </button>
                  </div>
                </div>
              </form>
            </div>
          </div>
        )}

        {cancelOpen && invoice && (
          <div className="fixed inset-0 z-50 flex items-center justify-center p-space-md bg-inverse-surface/40 backdrop-blur-md">
            <div
              role="dialog"
              aria-modal="true"
              aria-labelledby="cancel-dialog-title"
              className="w-full max-w-[620px] max-h-[92vh] flex flex-col bg-surface-container-lowest rounded-xl shadow-2xl overflow-hidden"
            >
              <form onSubmit={submitCancel} className="flex flex-col min-h-0">
                <div className="px-space-lg py-space-md bg-surface-container-low flex items-start justify-between gap-space-md">
                  <div className="flex items-start gap-space-md">
                    <div className="w-10 h-10 rounded-xl bg-error-container text-error flex items-center justify-center shrink-0 shadow-sm mt-0.5">
                      <span className="material-symbols-outlined text-[22px]">cancel</span>
                    </div>
                    <div className="flex flex-col gap-0.5">
                      <div className="flex items-center gap-space-sm flex-wrap">
                        <h2
                          id="cancel-dialog-title"
                          className="font-headline-md text-headline-md text-on-surface font-semibold tracking-tight mb-0"
                        >
                          Cancel invoice · {invoice.invoice_number}
                        </h2>
                        <span className="font-label-sm text-label-sm uppercase font-semibold px-2 py-0.5 rounded-full bg-error-container text-on-error-container">
                          Stock reversal only
                        </span>
                      </div>
                      <p className="font-body-sm text-body-sm text-on-surface-variant max-w-xl mb-0">
                        Cancellation reverses eligible stock and closes balance
                        collection. No money is returned here.
                      </p>
                    </div>
                  </div>
                  <button
                    type="button"
                    aria-label="Close cancellation dialog"
                    onClick={closeCancelDialog}
                    disabled={cancelSaving}
                    className="w-8 h-8 rounded-lg bg-surface hover:bg-surface-container-high text-on-surface flex items-center justify-center shrink-0"
                  >
                    <span className="material-symbols-outlined text-[20px]">close</span>
                  </button>
                </div>

                <div className="px-space-lg py-space-md flex flex-col gap-space-md overflow-y-auto">
                  <div className="grid grid-cols-1 sm:grid-cols-3 gap-space-sm">
                    <div className="p-space-sm rounded-xl bg-surface-container-low flex flex-col">
                      <span className="font-label-sm text-label-sm uppercase font-semibold text-on-surface-variant">Invoice total</span>
                      <strong className="font-numeric-stat text-body-lg text-on-surface">{formatCurrency(invoice.total)}</strong>
                    </div>
                    <div className="p-space-sm rounded-xl bg-secondary-fixed/60 flex flex-col">
                      <span className="font-label-sm text-label-sm uppercase font-semibold text-on-secondary-fixed">Paid</span>
                      <strong className="font-numeric-stat text-body-lg text-on-secondary-fixed">{formatCurrency(invoice.paid)}</strong>
                    </div>
                    <div className="p-space-sm rounded-xl bg-error-container/60 flex flex-col">
                      <span className="font-label-sm text-label-sm uppercase font-semibold text-on-error-container">Refund expected</span>
                      <strong className="font-numeric-stat text-body-lg text-on-error-container">{formatCurrency(remainingRefundable)}</strong>
                    </div>
                  </div>
                  <div className="p-space-md rounded-xl bg-error-container/70 flex items-start gap-space-sm">
                    <span className="material-symbols-outlined text-error text-[20px]">error_outline</span>
                    <div className="flex flex-col">
                      <span className="font-label-sm text-label-sm font-bold uppercase text-on-error-container">
                        Money will remain refund pending
                      </span>
                      <span className="font-body-sm text-body-sm text-on-error-container">
                        Use Issue Refund after cancellation to return {formatCurrency(remainingRefundable)} to the original tender modes.
                      </span>
                    </div>
                  </div>
                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-space-xs">
                    <label className="font-label-sm text-label-sm text-on-surface-variant">
                      Reason
                      <select
                        aria-label="Cancellation reason"
                        value={cancelReason}
                        onChange={(event) => {
                          setCancelReason(event.target.value);
                          setCancelRetryUuid("");
                        }}
                        disabled={cancelSaving}
                        className="mt-1 h-10 w-full px-space-md rounded-lg bg-surface-container-lowest text-on-surface font-body-md text-body-md"
                      >
                        {CANCELLATION_REASONS.map((reason) => (
                          <option key={reason.value} value={reason.value}>{reason.label}</option>
                        ))}
                      </select>
                    </label>
                    <label className="font-label-sm text-label-sm text-on-surface-variant">
                      Reference · optional
                      <input
                        aria-label="Cancellation reference"
                        value={cancelReference}
                        onChange={(event) => {
                          setCancelReference(event.target.value);
                          setCancelRetryUuid("");
                        }}
                        disabled={cancelSaving}
                        maxLength={120}
                        className="mt-1 h-10 w-full px-space-md rounded-lg bg-surface-container-lowest text-on-surface font-body-md text-body-md"
                      />
                    </label>
                  </div>
                  <label className="font-label-sm text-label-sm text-on-surface-variant">
                    Note · optional
                    <textarea
                      aria-label="Cancellation note"
                      rows={2}
                      value={cancelNote}
                      onChange={(event) => {
                        setCancelNote(event.target.value);
                        setCancelRetryUuid("");
                      }}
                      disabled={cancelSaving}
                      className="mt-1 w-full px-space-md py-2 rounded-lg bg-surface-container-lowest text-on-surface font-body-md text-body-md resize-none"
                    />
                  </label>
                  {cancelDialogError && (
                    <div role="alert" className="p-space-sm rounded-lg bg-error-container text-on-error-container font-body-sm text-body-sm">
                      {cancelDialogError}
                    </div>
                  )}
                </div>

                <div className="px-space-lg py-space-md bg-surface-container-low flex flex-col sm:flex-row items-center justify-between gap-space-md">
                  <span className="font-body-sm text-body-sm text-on-surface-variant">
                    Refund pending is a record of money owed to the customer, not a receivable.
                  </span>
                  <div className="flex items-center gap-space-sm">
                    <button
                      type="button"
                      onClick={closeCancelDialog}
                      disabled={cancelSaving}
                      className="h-10 px-space-md rounded-lg bg-surface-container-lowest hover:bg-surface-container text-on-surface font-label-md text-label-md shadow-sm"
                    >
                      Keep invoice
                    </button>
                    <button
                      type="submit"
                      disabled={cancelSaving}
                      className="h-10 px-space-lg rounded-lg bg-error hover:bg-on-error text-on-error font-label-md text-label-md font-semibold inline-flex items-center gap-1.5 shadow-sm"
                    >
                      <span className="material-symbols-outlined text-[18px]">cancel</span>
                      {cancelSaving ? "Cancelling…" : "Cancel invoice"}
                    </button>
                  </div>
                </div>
              </form>
            </div>
          </div>
        )}
      </div>
    </AppShell>
  );
}
