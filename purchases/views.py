from decimal import Decimal

from django.db import transaction
from django.db.models import Case, F, IntegerField, Value, When
from django.utils import timezone
from rest_framework import permissions, serializers, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response
from rest_framework import status
from .models import Purchase
from .serializers import PurchaseSerializer
from medicines import stock
from medicines.models import Medicine
from sales_approvals.serializers import PendingSaleSerializer
from sales_approvals.services import (
    agent_display_name,
    apply_customer_discounts,
    cart_requires_approval,
    create_pending_sale,
    find_auto_rejected_items,
)


class BulkPurchaseItemSerializer(serializers.Serializer):
    medicine_id = serializers.IntegerField(required=False)
    medicine_name = serializers.CharField()
    quantity = serializers.IntegerField(min_value=1)
    sale_unit = serializers.ChoiceField(choices=list(stock.SALE_UNITS), default=stock.PACK)
    price = serializers.DecimalField(max_digits=10, decimal_places=2, min_value=Decimal("0.01"))


class BulkPurchaseSerializer(serializers.Serializer):
    items = BulkPurchaseItemSerializer(many=True)
    customer_name = serializers.CharField(required=False, allow_blank=True)

class PurchaseViewSet(viewsets.ModelViewSet):
    queryset = Purchase.objects.all()
    serializer_class = PurchaseSerializer
    permission_classes = [permissions.IsAuthenticated]

    def get_queryset(self):
        profile = getattr(self.request.user, "profile", None)
        pharmacy_tin = getattr(profile, "pharmacy_tin", "")
        if not pharmacy_tin:
            return Purchase.objects.none()
        return super().get_queryset().filter(pharmacy_tin=pharmacy_tin)

    def _get_pharmacy_tin(self):
        profile = getattr(self.request.user, "profile", None)
        return getattr(profile, "pharmacy_tin", "")

    def _get_medicine_for_pharmacy(self, medicine_name, pharmacy_tin, medicine_id=None):
        medicines = Medicine.objects.filter(pharmacy_tin=pharmacy_tin)
        if medicine_id is not None:
            return medicines.filter(pk=medicine_id, name=medicine_name).first()

        today = timezone.localdate()
        return medicines.filter(name=medicine_name).order_by(
            Case(
                When(expiry_date__lt=today, then=Value(1)),
                default=Value(0),
                output_field=IntegerField(),
            ),
            F("expiry_date").asc(nulls_last=True),
            "created_at",
        ).first()

    def _validate_not_expired(self, medicine):
        if medicine.expiry_date and medicine.expiry_date < timezone.localdate():
            raise ValidationError(
                {"medicine_name": [f"{medicine.name}: Expired stock cannot be sold."]}
            )
    
    def perform_create(self, serializer):
        pharmacy_tin = self._get_pharmacy_tin()
        if not pharmacy_tin:
            raise ValidationError({"detail": "Missing pharmacy TIN for the current user."})

        # On create, serializer.instance is None.
        medicine_name = serializer.validated_data.get("medicine_name")
        requested_quantity = serializer.validated_data.get("quantity") or 0
        sale_unit = serializer.validated_data.get("sale_unit", stock.PACK)

        medicine = self._get_medicine_for_pharmacy(medicine_name, pharmacy_tin)
        if not medicine:
            raise ValidationError({"medicine_name": ["Medicine not found in inventory."]})
        self._validate_not_expired(medicine)
        if requested_quantity <= 0:
            raise ValidationError({"quantity": ["Quantity must be greater than zero."]})

        with transaction.atomic():
            # Decrement stock when recording a sale (opening a pack when selling loose).
            try:
                stock.deduct(medicine, requested_quantity, sale_unit)
            except stock.StockError as exc:
                raise ValidationError({"quantity": [exc.message]})
            medicine.save(update_fields=stock.STOCK_FIELDS)

            serializer.save(
                pharmacy_tin=pharmacy_tin,
                medicine=medicine,
                cost_price=stock.unit_cost(medicine, sale_unit),
                pack_quantity=stock.pack_equivalent(medicine, requested_quantity, sale_unit),
            )

    def perform_update(self, serializer):
        pharmacy_tin = self._get_pharmacy_tin()
        if not pharmacy_tin:
            raise ValidationError({"detail": "Missing pharmacy TIN for the current user."})

        old_purchase: Purchase = serializer.instance
        new_medicine_name = serializer.validated_data.get("medicine_name", old_purchase.medicine_name)
        new_quantity = serializer.validated_data.get("quantity", old_purchase.quantity)
        new_sale_unit = serializer.validated_data.get("sale_unit", old_purchase.sale_unit)

        if new_quantity <= 0:
            raise ValidationError({"quantity": ["Quantity must be greater than zero."]})

        with transaction.atomic():
            # Restock the old medicine, then decrement the new one.
            old_medicine = old_purchase.medicine
            if old_medicine is None or old_medicine.pharmacy_tin != pharmacy_tin:
                old_medicine = self._get_medicine_for_pharmacy(old_purchase.medicine_name, pharmacy_tin)
            if old_medicine:
                stock.restock(old_medicine, old_purchase.quantity, old_purchase.sale_unit)
                old_medicine.save(update_fields=stock.STOCK_FIELDS)

            new_medicine = (
                old_medicine
                if old_medicine and new_medicine_name == old_purchase.medicine_name
                else self._get_medicine_for_pharmacy(new_medicine_name, pharmacy_tin)
            )
            if not new_medicine:
                raise ValidationError({"medicine_name": ["Medicine not found in inventory."]})
            self._validate_not_expired(new_medicine)
            try:
                stock.deduct(new_medicine, new_quantity, new_sale_unit)
            except stock.StockError as exc:
                raise ValidationError({"quantity": [exc.message]})
            new_medicine.save(update_fields=stock.STOCK_FIELDS)

            serializer.save(
                pharmacy_tin=pharmacy_tin,
                medicine=new_medicine,
                cost_price=stock.unit_cost(new_medicine, new_sale_unit),
                pack_quantity=stock.pack_equivalent(new_medicine, new_quantity, new_sale_unit),
            )

    def perform_destroy(self, instance: Purchase):
        pharmacy_tin = self._get_pharmacy_tin()
        if not pharmacy_tin:
            raise ValidationError({"detail": "Missing pharmacy TIN for the current user."})

        with transaction.atomic():
            medicine = instance.medicine
            if medicine is None or medicine.pharmacy_tin != pharmacy_tin:
                medicine = self._get_medicine_for_pharmacy(instance.medicine_name, pharmacy_tin)
            if medicine:
                stock.restock(medicine, instance.quantity, instance.sale_unit)
                medicine.save(update_fields=stock.STOCK_FIELDS)
            instance.delete()

    @action(detail=False, methods=["post"], url_path="bulk_create")
    def bulk_create(self, request):
        pharmacy_tin = self._get_pharmacy_tin()
        if not pharmacy_tin:
            raise ValidationError({"detail": "Missing pharmacy TIN for the current user."})

        serializer = BulkPurchaseSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        items = serializer.validated_data["items"]

        if not items:
            raise ValidationError({"items": ["Please add at least one medicine to sell."]})

        medicine_map = {}
        medicine_ids_for_items = []
        resolved_items = []

        for item in items:
            medicine_name = item["medicine_name"]
            medicine = self._get_medicine_for_pharmacy(
                medicine_name,
                pharmacy_tin,
                item.get("medicine_id"),
            )
            if not medicine:
                raise ValidationError({"items": [f"{medicine_name}: Medicine not found in inventory."]})
            self._validate_not_expired(medicine)

            if item["sale_unit"] == stock.LOOSE and not stock.is_splittable(medicine):
                raise ValidationError({"items": [f"{medicine_name} cannot be sold loose."]})

            medicine_map[medicine.pk] = medicine
            medicine_ids_for_items.append(medicine.pk)
            resolved_items.append(
                {
                    "medicine": medicine,
                    "medicine_name": medicine_name,
                    "quantity": item["quantity"],
                    "sale_unit": item["sale_unit"],
                    "price": item["price"],
                }
            )

        customer_name = apply_customer_discounts(
            pharmacy_tin,
            serializer.validated_data.get("customer_name", ""),
            resolved_items,
        )
        # Keep the persisted-purchase loop below in step with discounted prices.
        for item, resolved in zip(items, resolved_items):
            item["price"] = resolved["price"]

        auto_reject_messages = find_auto_rejected_items(pharmacy_tin, resolved_items)
        if auto_reject_messages:
            raise ValidationError({"items": auto_reject_messages})

        if cart_requires_approval(pharmacy_tin, resolved_items):
            pending = create_pending_sale(
                request.user, pharmacy_tin, resolved_items, customer_name
            )
            return Response(
                {
                    "detail": "Sale held for manager approval. Inventory was not changed.",
                    "pending": True,
                    "pending_sale": PendingSaleSerializer(pending).data,
                },
                status=status.HTTP_202_ACCEPTED,
            )

        created_purchases = []

        with transaction.atomic():
            locked_medicines = {
                medicine.pk: medicine
                for medicine in Medicine.objects.select_for_update().filter(
                    pharmacy_tin=pharmacy_tin,
                    pk__in=medicine_map,
                )
            }
            if len(locked_medicines) != len(medicine_map):
                raise ValidationError({"items": ["A selected medicine batch is no longer available."]})

            for medicine in locked_medicines.values():
                self._validate_not_expired(medicine)

            for item, medicine_id, resolved in zip(items, medicine_ids_for_items, resolved_items):
                medicine = locked_medicines[medicine_id]
                medicine_name = item["medicine_name"]
                quantity = item["quantity"]
                price = item["price"]

                sale_unit = item["sale_unit"]
                # Lines are taken in order, so selling loose opens a new pack only when the opened one runs out.
                try:
                    stock.deduct(medicine, quantity, sale_unit)
                except stock.StockError as exc:
                    raise ValidationError({"items": [exc.message]})
                medicine.save(update_fields=stock.STOCK_FIELDS)

                purchase = Purchase.objects.create(
                    pharmacy_tin=pharmacy_tin,
                    medicine=medicine,
                    medicine_name=medicine_name,
                    quantity=quantity,
                    sale_unit=sale_unit,
                    pack_quantity=stock.pack_equivalent(medicine, quantity, sale_unit),
                    price=price,
                    total_price=quantity * price,
                    cost_price=stock.unit_cost(medicine, sale_unit),
                    customer_name=customer_name,
                    discount_percent=resolved.get("discount_percent"),
                    list_price=resolved.get("list_price"),
                    rule_trigger="none",
                    sold_by=request.user,
                    sold_by_name=agent_display_name(request.user),
                )
                created_purchases.append(purchase)

        return Response(
            {
                "detail": f"Recorded {len(created_purchases)} sale item(s).",
                "results": PurchaseSerializer(created_purchases, many=True).data,
            },
            status=status.HTTP_201_CREATED,
        )
