from decimal import Decimal, InvalidOperation

from django.db import transaction
from django.db.models import Q
from django.utils.dateparse import parse_date
from rest_framework import permissions, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import ValidationError
from rest_framework.filters import OrderingFilter
from rest_framework.parsers import MultiPartParser
from rest_framework.response import Response
from rest_framework import status

from openpyxl import load_workbook
from sales_approvals.services import agent_display_name
from suppliers.models import Supplier

from django.utils import timezone

from . import stock as dispensing
from .models import CreditPayment, Medicine, StockLoss, StockOut
from .serializers import (
    CreditPaymentSerializer,
    MedicineSerializer,
    RegisterStockLossSerializer,
    StockLossSerializer,
    StockOutRecordSerializer,
    StockOutSerializer,
)

# Category values are stored as slugs, but people search by the label they see in the UI.
CATEGORY_LABELS = {
    "vitamins_minerals": "Vitamins & Minerals",
    "anti_helminthic": "Anti-helminthic",
    "cvs_drugs": "CVS Drugs",
    "antibiotics": "Antibiotics Drugs",
    "git_drugs": "GIT Drugs",
    "analgesics": "Analgesics Drugs",
    "hormonal": "Hormonal Drugs",
    "ophthalmology": "Ophthalmology Drugs",
    "anti_fungal": "Anti-Fungal Drugs",
    "dermatology": "Dermatology Drugs",
    "cosmetics": "Cosmetics",
    "anti_pain": "Anti-pain",
    "hypertensive_diabetics": "Hypertensive & Diabetics",
    "cardiovascular": "CardioVascular Drugs",
    "medical_supplies": "Medical Supplies & Equipments",
    "cns_drugs": "CNS Drugs",
    "respiratory": "Respiratory Drugs",
    "sanitary_pad": "Sanitary Pad",
}


def apply_medicine_search(qs, raw):
    """Every word must match the name, batch, supplier or category (by value or label)."""
    for term in (raw or "").split():
        t = term.lower()
        categories = [
            value
            for value, label in CATEGORY_LABELS.items()
            if t in label.lower() or t in value.replace("_", " ")
        ]
        qs = qs.filter(
            Q(name__icontains=term)
            | Q(batch_number__icontains=term)
            | Q(supplier__supplier_name__icontains=term)
            | Q(category__in=categories)
        )
    return qs


class MedicineViewSet(viewsets.ModelViewSet):
    queryset = Medicine.objects.all()
    serializer_class = MedicineSerializer
    permission_classes = [permissions.IsAuthenticated]
    filter_backends = [OrderingFilter]
    ordering_fields = ["created_at", "updated_at", "name", "category", "quantity", "price", "cost", "expiry_date"]
    ordering = ["-created_at"]

    def get_queryset(self):
        profile = getattr(self.request.user, "profile", None)
        pharmacy_tin = getattr(profile, "pharmacy_tin", "")
        if not pharmacy_tin:
            return Medicine.objects.none()
        qs = super().get_queryset().filter(pharmacy_tin=pharmacy_tin).select_related("supplier")

        # Optional filter by day the medicine was registered/created.
        created_date = self.request.query_params.get("created_date")
        if created_date:
            parsed = parse_date(created_date)
            if not parsed:
                raise ValidationError({"created_date": ["Invalid date format. Use YYYY-MM-DD."]})
            qs = qs.filter(created_at__date=parsed)

        return apply_medicine_search(qs, self.request.query_params.get("search"))
    
    def perform_create(self, serializer):
        profile = getattr(self.request.user, "profile", None)
        pharmacy_tin = getattr(profile, "pharmacy_tin", "")
        if not pharmacy_tin:
            raise ValidationError({"detail": "Missing pharmacy TIN for the current user."})
        serializer.save(pharmacy_tin=pharmacy_tin)

    def perform_update(self, serializer):
        profile = getattr(self.request.user, "profile", None)
        pharmacy_tin = getattr(profile, "pharmacy_tin", "")
        if not pharmacy_tin:
            raise ValidationError({"detail": "Missing pharmacy TIN for the current user."})
        serializer.save(pharmacy_tin=pharmacy_tin)

    @action(detail=False, methods=["get"], url_path="losses", pagination_class=None)
    def losses(self, request):
        """All damaged/wasted records for this pharmacy, newest first."""
        profile = getattr(request.user, "profile", None)
        pharmacy_tin = getattr(profile, "pharmacy_tin", "")
        if not pharmacy_tin:
            return Response([])
        qs = StockLoss.objects.filter(pharmacy_tin=pharmacy_tin).select_related("medicine", "created_by")
        return Response(StockLossSerializer(qs, many=True).data)

    @staticmethod
    def _tin(request):
        profile = getattr(request.user, "profile", None)
        tin = getattr(profile, "pharmacy_tin", "")
        if not tin:
            raise ValidationError({"detail": "Missing pharmacy TIN for the current user."})
        return tin

    @staticmethod
    def _total(medicine):
        return (Decimal(medicine.received_quantity) * Decimal(medicine.cost)).quantize(Decimal("0.01"))

    @staticmethod
    def _amount(value):
        try:
            amount = Decimal(str(value)).quantize(Decimal("0.01"))
        except (TypeError, ValueError, InvalidOperation):
            raise ValidationError({"items": ["Enter a valid amount."]})
        if amount <= 0:
            raise ValidationError({"items": ["Each payment must be greater than zero."]})
        return amount

    @action(detail=False, methods=["get"], url_path="credit_payments", pagination_class=None)
    def credit_payments(self, request):
        """Every credit payment recorded for this pharmacy, newest first."""
        pharmacy_tin = self._tin(request)
        qs = CreditPayment.objects.filter(pharmacy_tin=pharmacy_tin).select_related(
            "medicine", "medicine__supplier", "created_by"
        )
        return Response(CreditPaymentSerializer(qs, many=True).data)

    @action(detail=False, methods=["patch", "delete"], url_path=r"credit_payments/(?P<payment_id>\d+)")
    def credit_payment_detail(self, request, payment_id=None):
        """
        PATCH: change a payment's amount; the medicine's paid amount follows.
        DELETE: remove a payment; the medicine goes back to what it was before that payment.
        """
        pharmacy_tin = self._tin(request)
        with transaction.atomic():
            payment = (
                CreditPayment.objects.select_for_update()
                .filter(pharmacy_tin=pharmacy_tin, pk=payment_id)
                .select_related("medicine")
                .first()
            )
            if payment is None:
                raise ValidationError({"detail": "Payment not found."})
            medicine = Medicine.objects.select_for_update().get(pk=payment.medicine_id)
            paid = Decimal(medicine.paid_amount)

            if request.method == "DELETE":
                medicine.paid_amount = max(Decimal("0.00"), paid - Decimal(payment.amount))
                medicine.save(update_fields=["paid_amount", "updated_at"])
                payment.delete()
                return Response(status=status.HTTP_204_NO_CONTENT)

            amount = self._amount(request.data.get("amount"))
            total = self._total(medicine)
            new_paid = paid - Decimal(payment.amount) + amount
            if new_paid > total + Decimal("0.005"):
                room = total - (paid - Decimal(payment.amount))
                raise ValidationError(
                    {"amount": [f"{medicine.name}: the most this payment can be is {room}."]}
                )
            medicine.paid_amount = min(total, new_paid)
            medicine.save(update_fields=["paid_amount", "updated_at"])
            payment.amount = amount
            payment.fully_paid = new_paid >= total - Decimal("0.005")
            payment.save(update_fields=["amount", "fully_paid", "updated_at"])
            payment = CreditPayment.objects.select_related("medicine", "medicine__supplier", "created_by").get(pk=payment.pk)
            return Response(CreditPaymentSerializer(payment).data)

    @action(detail=False, methods=["post"], url_path="pay_credit")
    def pay_credit(self, request):
        """
        Record a full or partial payment against credit stock lines.
        Body: {"items": [{"medicine_id": 1, "amount": "250.00"}, ...]}
        Each line is stored as its own payment so it can be edited or deleted later.
        """
        pharmacy_tin = self._tin(request)
        raw_items = request.data.get("items")
        if not isinstance(raw_items, list) or not raw_items:
            raise ValidationError({"items": ["Add at least one credit item to pay."]})

        requested = {}
        for raw in raw_items:
            try:
                medicine_id = int(raw.get("medicine_id"))
            except (TypeError, ValueError, AttributeError):
                raise ValidationError({"items": ["Each line needs a medicine and an amount."]})
            requested[medicine_id] = requested.get(medicine_id, Decimal("0")) + self._amount(raw.get("amount"))

        created = []
        with transaction.atomic():
            medicines = {
                m.pk: m
                for m in Medicine.objects.select_for_update().filter(pharmacy_tin=pharmacy_tin, pk__in=requested)
            }
            if len(medicines) != len(requested):
                raise ValidationError({"items": ["One or more medicines were not found."]})

            for medicine_id, amount in requested.items():
                medicine = medicines[medicine_id]
                total = self._total(medicine)
                due = total - Decimal(medicine.paid_amount)
                if due <= Decimal("0.01"):
                    raise ValidationError({"items": [f"{medicine.name} is already fully paid."]})
                if amount > due + Decimal("0.005"):
                    raise ValidationError(
                        {"items": [f"{medicine.name}: payment {amount} is more than the remaining credit {due}."]}
                    )
                medicine.paid_amount = min(total, Decimal(medicine.paid_amount) + amount)
                medicine.save(update_fields=["paid_amount", "updated_at"])
                created.append(
                    CreditPayment.objects.create(
                        pharmacy_tin=pharmacy_tin,
                        medicine=medicine,
                        amount=amount,
                        fully_paid=Decimal(medicine.paid_amount) >= total - Decimal("0.005"),
                        created_by=request.user,
                    )
                )

        return Response(
            {
                "detail": f"Recorded payment for {len(created)} credit item(s).",
                "results": CreditPaymentSerializer(created, many=True).data,
            },
            status=status.HTTP_201_CREATED,
        )

    @action(detail=False, methods=["get"], url_path="stock_outs", pagination_class=None)
    def stock_outs(self, request):
        """Every store-to-dispensary movement for this pharmacy, newest first."""
        qs = StockOut.objects.filter(pharmacy_tin=self._tin(request))
        return Response(StockOutRecordSerializer(qs, many=True).data)

    @action(detail=False, methods=["post"], url_path="stock_out")
    def stock_out(self, request):
        """
        Move packs from the store to the dispensary so they can be sold.
        Body: {"items": [{"medicine_id": 1, "quantity": 5}, ...]}
        """
        pharmacy_tin = self._tin(request)
        serializer = StockOutSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        requested = {}
        for item in serializer.validated_data["items"]:
            requested[item["medicine_id"]] = requested.get(item["medicine_id"], 0) + item["quantity"]

        with transaction.atomic():
            medicines = {
                m.pk: m
                for m in Medicine.objects.select_for_update().filter(pharmacy_tin=pharmacy_tin, pk__in=requested)
            }
            if len(medicines) != len(requested):
                raise ValidationError({"items": ["One or more medicines were not found."]})

            today = timezone.localdate()
            for medicine_id, quantity in requested.items():
                medicine = medicines[medicine_id]
                if medicine.expiry_date and medicine.expiry_date < today:
                    raise ValidationError({"items": [f"{medicine.name} is expired and cannot be stocked out."]})
                try:
                    dispensing.stock_out(medicine, quantity)
                except dispensing.StockError as exc:
                    raise ValidationError({"items": [exc.message]})
                medicine.save(update_fields=["dispensary_quantity", "updated_at"])
                StockOut.objects.create(
                    pharmacy_tin=pharmacy_tin,
                    medicine=medicine,
                    medicine_name=medicine.name,
                    batch_number=medicine.batch_number,
                    unit=medicine.unit,
                    quantity=quantity,
                    note=serializer.validated_data.get("note", "").strip(),
                    created_by=request.user,
                    created_by_name=agent_display_name(request.user),
                )

        return Response({"detail": f"Stocked out {len(requested)} medicine(s). They are ready to sell."})

    @action(detail=False, methods=["post"], url_path="register_loss")
    def register_loss(self, request):
        """
        Remove stock as damaged/wasted, or recall it to the supplier. A recall also takes the
        returned units off what was received, so what is owed for the line goes down.
        """
        profile = getattr(request.user, "profile", None)
        pharmacy_tin = getattr(profile, "pharmacy_tin", "")
        if not pharmacy_tin:
            raise ValidationError({"detail": "Missing pharmacy TIN for the current user."})

        serializer = RegisterStockLossSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        # Merge duplicate medicine ids so stock is checked against the combined amount.
        requested = {}
        for item in data["items"]:
            requested[item["medicine_id"]] = requested.get(item["medicine_id"], 0) + item["quantity"]

        records = []
        refunds = []
        with transaction.atomic():
            medicines = {
                m.pk: m
                for m in Medicine.objects.select_for_update().filter(
                    pharmacy_tin=pharmacy_tin, pk__in=requested
                )
            }
            if len(medicines) != len(requested):
                raise ValidationError({"items": ["One or more medicines were not found."]})

            for medicine_id, quantity in requested.items():
                medicine = medicines[medicine_id]
                if quantity > medicine.quantity:
                    raise ValidationError(
                        {
                            "items": [
                                f"{medicine.name}: only {medicine.quantity} in stock, cannot remove {quantity}."
                            ]
                        }
                    )
                medicine.quantity = medicine.quantity - quantity
                # Take it from the store first; the dispensary only shrinks if the store runs out.
                medicine.dispensary_quantity = min(medicine.dispensary_quantity, medicine.quantity)
                changed = ["quantity", "dispensary_quantity", "updated_at"]
                if data["kind"] == StockLoss.KIND_RECALL:
                    medicine.received_quantity = max(0, medicine.received_quantity - quantity)
                    total = self._total(medicine)
                    paid = Decimal(medicine.paid_amount)
                    if paid > total:
                        refunds.append(f"{medicine.name}: {paid - total}")
                        medicine.paid_amount = total
                    changed += ["received_quantity", "paid_amount"]
                medicine.save(update_fields=changed)
                records.append(
                    StockLoss.objects.create(
                        pharmacy_tin=pharmacy_tin,
                        medicine=medicine,
                        medicine_name=medicine.name,
                        batch_number=medicine.batch_number,
                        kind=data["kind"],
                        quantity=quantity,
                        cost_price=medicine.cost,
                        note=data.get("note", ""),
                        created_by=request.user,
                    )
                )

        return Response(
            {
                "detail": (
                    f"Recorded {len(records)} "
                    f"{'recalled' if data['kind'] == StockLoss.KIND_RECALL else 'damaged/wasted'} item(s)."
                    + (f" Supplier owes you back (ETB) {'; '.join(refunds)}." if refunds else "")
                ),
                "results": StockLossSerializer(records, many=True).data,
            },
            status=status.HTTP_201_CREATED,
        )

    @action(detail=False, methods=["post"], url_path="import_excel", parser_classes=[MultiPartParser])
    def import_excel(self, request):
        """
        Accepts an .xlsx file and bulk-creates medicines for the current pharmacy.

        Expected columns (header row, case-insensitive):
        - name (required)
        - category (optional)
        - price (required)
        - cost (optional)
        - quantity (required)
        - batch_number (optional)
        - expiry_date (optional, YYYY-MM-DD or Excel date)
        - description (required)
        - supplier_name (required)
        - supplier_phone (required)
        - supplier_email (optional)
        """
        profile = getattr(request.user, "profile", None)
        pharmacy_tin = getattr(profile, "pharmacy_tin", "")
        if not pharmacy_tin:
            raise ValidationError({"detail": "Missing pharmacy TIN for the current user."})

        upload = request.FILES.get("file")
        if not upload:
            raise ValidationError({"file": ["Missing file."]})
        if not upload.name.lower().endswith(".xlsx"):
            raise ValidationError({"file": ["Only .xlsx files are supported."]})

        try:
            wb = load_workbook(filename=upload, data_only=True)
            ws = wb.active
        except Exception:
            raise ValidationError({"file": ["Invalid Excel file."]})

        rows = list(ws.iter_rows(values_only=True))
        if not rows:
            raise ValidationError({"file": ["Excel file is empty."]})

        header = [str(c).strip().lower() if c is not None else "" for c in rows[0]]
        if not any(header):
            raise ValidationError({"file": ["Missing header row."]})

        def col(name: str):
            return header.index(name) if name in header else None

        required = ["name", "price", "quantity", "description", "supplier_name", "supplier_phone"]
        missing = [c for c in required if c not in header]
        if missing:
            raise ValidationError({"file": [f"Missing required columns: {', '.join(missing)}"]})

        idx = {
            "name": col("name"),
            "category": col("category"),
            "dosage": col("dosage"),
            "price": col("price"),
            "cost": col("cost"),
            "quantity": col("quantity"),
            "batch_number": col("batch_number"),
            "expiry_date": col("expiry_date"),
            "description": col("description"),
            "supplier_name": col("supplier_name"),
            "supplier_phone": col("supplier_phone"),
            "supplier_email": col("supplier_email"),
        }

        created = 0
        errors = []

        for i, row in enumerate(rows[1:], start=2):  # 1-based row index, header=1
            # skip empty rows
            if not row or all(cell is None or str(cell).strip() == "" for cell in row):
                continue

            def get(key: str):
                j = idx.get(key)
                return row[j] if j is not None and j < len(row) else None

            payload = {
                "name": (str(get("name")).strip() if get("name") is not None else ""),
                "category": (str(get("category")).strip() if get("category") is not None else ""),
                "dosage": (str(get("dosage")).strip().lower() if get("dosage") is not None else ""),
                "price": get("price"),
                "cost": get("cost") if get("cost") is not None else 0,
                "quantity": get("quantity"),
                "batch_number": (str(get("batch_number")).strip() if get("batch_number") is not None else ""),
                "expiry_date": get("expiry_date"),
                "description": (str(get("description")).strip() if get("description") is not None else ""),
                "supplier_name": (str(get("supplier_name")).strip() if get("supplier_name") is not None else ""),
                "supplier_phone": (str(get("supplier_phone")).strip() if get("supplier_phone") is not None else ""),
                "supplier_email": (str(get("supplier_email")).strip() if get("supplier_email") is not None else ""),
            }

            # Normalize expiry_date
            expiry = payload.get("expiry_date")
            if isinstance(expiry, str):
                expiry = parse_date(expiry.strip())
            # If Excel date comes as datetime/date, keep only date.
            if hasattr(expiry, "date"):
                try:
                    expiry = expiry.date()
                except Exception:
                    pass
            payload["expiry_date"] = expiry if expiry else None

            supplier_name = payload["supplier_name"]
            supplier = None
            if supplier_name:
                supplier, _ = Supplier.objects.get_or_create(
                    pharmacy_tin=pharmacy_tin,
                    supplier_name=supplier_name,
                    defaults={
                        "supplier_phone": payload["supplier_phone"],
                        "supplier_email": payload["supplier_email"],
                    },
                )

                supplier_changed = False
                if payload["supplier_phone"] and supplier.supplier_phone != payload["supplier_phone"]:
                    supplier.supplier_phone = payload["supplier_phone"]
                    supplier_changed = True
                if payload["supplier_email"] != supplier.supplier_email:
                    supplier.supplier_email = payload["supplier_email"]
                    supplier_changed = True
                if supplier_changed:
                    supplier.save(update_fields=["supplier_phone", "supplier_email", "updated_at"])

            serializer_payload = {
                "supplier_id": supplier.id if supplier else None,
                "name": payload["name"],
                "category": payload["category"],
                "dosage": payload["dosage"],
                "price": payload["price"],
                "cost": payload["cost"],
                "quantity": payload["quantity"],
                "batch_number": payload["batch_number"],
                "expiry_date": payload["expiry_date"],
                "description": payload["description"],
            }

            serializer = MedicineSerializer(data=serializer_payload, context={"request": request})
            if not serializer.is_valid():
                errors.append({"row": i, "errors": serializer.errors})
                continue

            serializer.save(pharmacy_tin=pharmacy_tin)
            created += 1

        return Response(
            {
                "detail": f"Imported {created} medicines.",
                "created": created,
                "failed": len(errors),
                "errors": errors[:50],
            },
            status=status.HTTP_200_OK,
        )
