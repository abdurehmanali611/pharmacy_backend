from decimal import ROUND_HALF_UP, Decimal

from django.db import transaction
from django.db.models import Case, F, IntegerField, Value, When
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from medicines import stock
from medicines.models import Medicine
from purchases.models import Purchase
from purchases.serializers import PurchaseSerializer

from .models import ApprovalRequiredMedicine, DiscountRule, PendingSale, PendingSaleLine, QuantitySaleRule


def agent_display_name(user):
    """Full name when the profile has one, otherwise the username."""
    if user is None:
        return ""
    profile = getattr(user, "profile", None)
    return (getattr(profile, "full_name", "") or user.get_username() or "").strip()


def get_pharmacy_tin(user):
    profile = getattr(user, "profile", None)
    return getattr(profile, "pharmacy_tin", "") or ""


def get_medicine_for_pharmacy(medicine_name, pharmacy_tin, medicine_id=None):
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


def validate_not_expired(medicine):
    if medicine.expiry_date and medicine.expiry_date < timezone.localdate():
        raise ValidationError(
            {"medicine_name": [f"{medicine.name}: Expired stock cannot be sold."]}
        )


def quantity_in_band(quantity, threshold, final):
    if quantity < threshold:
        return False
    if final is not None and quantity > final:
        return False
    return True


def get_quantity_rule(pharmacy_tin, medicine):
    return QuantitySaleRule.objects.filter(
        pharmacy_tin=pharmacy_tin, medicine=medicine
    ).first()


def cart_pack_totals(resolved_items):
    """Everything in the cart per medicine, counted in whole packs (loose units become fractions)."""
    totals = {}
    for item in resolved_items:
        medicine = item["medicine"]
        totals[medicine.pk] = totals.get(medicine.pk, Decimal("0")) + stock.pack_equivalent(
            medicine, item["quantity"], item.get("sale_unit", stock.PACK)
        )
    return totals


def rule_quantity(medicine, pack_total, rule):
    """Express a cart total in the unit the rule was written in (packs, or loose units)."""
    if rule is not None and rule.unit == stock.LOOSE and stock.is_splittable(medicine):
        return pack_total * stock.pack_size(medicine)
    return pack_total


def rule_unit_name(medicine, rule):
    if rule is not None and rule.unit == stock.LOOSE and stock.is_splittable(medicine):
        return stock.loose_label(medicine)
    return medicine.unit or "pack"


def quantity_exceeds_final(quantity, rule):
    """Rule 1 with a final cap: qty above final is auto-rejected."""
    return bool(rule and rule.final is not None and quantity > rule.final)


def evaluate_item_trigger(pharmacy_tin, medicine, pack_total):
    """`pack_total` is the cart's total for this medicine in whole packs (fractions allowed)."""
    if ApprovalRequiredMedicine.objects.filter(
        pharmacy_tin=pharmacy_tin, medicine=medicine
    ).exists():
        return PendingSaleLine.TRIGGER_NEEDS_APPROVAL

    rule = get_quantity_rule(pharmacy_tin, medicine)
    if rule is None:
        return PendingSaleLine.TRIGGER_NONE
    quantity = rule_quantity(medicine, pack_total, rule)
    if quantity_exceeds_final(quantity, rule):
        return PendingSaleLine.TRIGGER_NONE
    if quantity_in_band(quantity, rule.threshold, rule.final):
        return PendingSaleLine.TRIGGER_QUANTITY_BAND

    return PendingSaleLine.TRIGGER_NONE


def _plain(number):
    number = Decimal(number).normalize()
    return format(number, "f")


def find_auto_rejected_items(pharmacy_tin, resolved_items):
    """
    Rule 1 items requested above final are auto-rejected.
    Totals are added up per medicine across the whole cart, in the rule's own unit.
    Returns list of human-readable rejection messages.
    """
    messages = []
    totals = cart_pack_totals(resolved_items)
    seen = set()
    for item in resolved_items:
        medicine = item["medicine"]
        if medicine.pk in seen:
            continue
        seen.add(medicine.pk)
        rule = get_quantity_rule(pharmacy_tin, medicine)
        quantity = rule_quantity(medicine, totals[medicine.pk], rule)
        if quantity_exceeds_final(quantity, rule):
            unit = rule_unit_name(medicine, rule)
            messages.append(
                f"{item['medicine_name']}: quantity {_plain(quantity)} {unit} exceeds the allowed "
                f"maximum of {rule.final} {unit}. Sale auto-rejected."
            )
    return messages


def cart_requires_approval(pharmacy_tin, resolved_items):
    """resolved_items: list of dicts with medicine, quantity, sale_unit."""
    totals = cart_pack_totals(resolved_items)
    for item in resolved_items:
        medicine = item["medicine"]
        trigger = evaluate_item_trigger(pharmacy_tin, medicine, totals[medicine.pk])
        if trigger != PendingSaleLine.TRIGGER_NONE:
            return True
    return False


def apply_customer_discounts(pharmacy_tin, customer_name, resolved_items):
    """
    Apply the saved customer's discount rules to resolved cart items.

    Matches rules by customer name (case-insensitive) and medicines by name, so every
    batch of a discounted medicine qualifies. If several rules cover an item, the
    highest percentage wins. Items without a matching rule keep their full price.
    Mutates each item's "price" and sets "discount_percent" (None when not discounted).
    Returns the canonical customer name, or "" when no customer was chosen.
    """
    customer_name = (customer_name or "").strip()
    for item in resolved_items:
        item["list_price"] = Decimal(item["price"])
    if not customer_name:
        for item in resolved_items:
            item["discount_percent"] = None
        return ""

    rules = list(
        DiscountRule.objects.filter(
            pharmacy_tin=pharmacy_tin, customer_name__iexact=customer_name
        ).prefetch_related("medicines")
    )
    if not rules:
        raise ValidationError({"customer_name": ["This customer has no saved discount."]})

    best = {}
    for rule in rules:
        for medicine in rule.medicines.all():
            key = medicine.name.strip().lower()
            if key not in best or rule.percentage > best[key]:
                best[key] = rule.percentage

    for item in resolved_items:
        percent = best.get(item["medicine"].name.strip().lower())
        if percent is None:
            item["discount_percent"] = None
            continue
        price = Decimal(item["price"])
        discounted = (price * (Decimal("100") - percent) / Decimal("100")).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )
        item["price"] = max(discounted, Decimal("0.01"))
        item["discount_percent"] = percent
    return rules[0].customer_name


def create_pending_sale(user, pharmacy_tin, resolved_items, customer_name=""):
    totals = cart_pack_totals(resolved_items)
    with transaction.atomic():
        pending = PendingSale.objects.create(
            pharmacy_tin=pharmacy_tin,
            status=PendingSale.STATUS_AWAITING_MANAGER,
            created_by=user,
            customer_name=customer_name,
        )
        for item in resolved_items:
            medicine = item["medicine"]
            quantity = item["quantity"]
            trigger = evaluate_item_trigger(pharmacy_tin, medicine, totals[medicine.pk])
            PendingSaleLine.objects.create(
                pending_sale=pending,
                medicine=medicine,
                medicine_name=item["medicine_name"],
                sale_unit=item.get("sale_unit", stock.PACK),
                original_quantity=quantity,
                original_price=item["price"],
                discount_percent=item.get("discount_percent"),
                list_price=item.get("list_price"),
                trigger=trigger,
                is_attachment=False,
            )
        return pending


def ensure_mutual_exclusion(pharmacy_tin, medicine_ids, for_rule):
    medicine_ids = list({int(mid) for mid in medicine_ids})
    if for_rule == "quantity":
        conflict = ApprovalRequiredMedicine.objects.filter(
            pharmacy_tin=pharmacy_tin, medicine_id__in=medicine_ids
        ).select_related("medicine")
        if conflict.exists():
            names = ", ".join(c.medicine.name for c in conflict)
            raise ValidationError(
                {
                    "medicine_id": [
                        f"Already marked Needs Approval: {names}. Remove that rule first."
                    ]
                }
            )
    elif for_rule == "approval":
        conflict = QuantitySaleRule.objects.filter(
            pharmacy_tin=pharmacy_tin, medicine_id__in=medicine_ids
        ).select_related("medicine")
        if conflict.exists():
            names = ", ".join(c.medicine.name for c in conflict)
            raise ValidationError(
                {
                    "medicine_id": [
                        f"Already has a quantity band: {names}. Remove that rule first."
                    ]
                }
            )


def settle_pending_sale(pending: PendingSale):
    """Create purchases from pharmacist-confirmed lines. Inventory decremented here."""
    if pending.status != PendingSale.STATUS_AWAITING_PHARMACIST:
        raise ValidationError({"detail": "Sale is not awaiting pharmacist confirmation."})

    lines = list(
        pending.lines.select_related("medicine").filter(
            pharmacist_quantity__isnull=False
        )
    )
    if not lines:
        raise ValidationError({"detail": "No confirmed line quantities to settle."})

    pharmacy_tin = pending.pharmacy_tin
    created_purchases = []

    with transaction.atomic():
        medicine_ids = [line.medicine_id for line in lines if line.medicine_id]
        locked = {
            m.pk: m
            for m in Medicine.objects.select_for_update().filter(
                pharmacy_tin=pharmacy_tin, pk__in=medicine_ids
            )
        }

        for line in lines:
            qty = line.pharmacist_quantity
            if qty is None or qty <= 0:
                raise ValidationError(
                    {"items": [f"{line.medicine_name}: Confirmed quantity is required."]}
                )

            # Attachments and rule-2 bands require pharmacist qty inside manager band.
            needs_band = line.is_attachment or line.trigger == PendingSaleLine.TRIGGER_NEEDS_APPROVAL
            if needs_band:
                if line.qty_threshold is None:
                    raise ValidationError(
                        {"items": [f"{line.medicine_name}: Manager quantity band is missing."]}
                    )
                if not quantity_in_band(qty, line.qty_threshold, line.qty_final):
                    band = (
                        f">={line.qty_threshold}"
                        if line.qty_final is None
                        else f"{line.qty_threshold}-{line.qty_final}"
                    )
                    raise ValidationError(
                        {"items": [f"{line.medicine_name}: Quantity must be within {band}."]}
                    )
            elif line.trigger == PendingSaleLine.TRIGGER_QUANTITY_BAND:
                # Keep original cart qty unless pharmacist overrode (same band check optional)
                pass

            medicine = locked.get(line.medicine_id) if line.medicine_id else None
            if medicine is None and not line.is_attachment:
                raise ValidationError(
                    {"items": [f"{line.medicine_name}: Medicine not found in inventory."]}
                )

            price = line.effective_price()
            sale_unit = line.sale_unit or stock.PACK
            cost_price = stock.unit_cost(medicine, sale_unit) if medicine else Decimal("0.00")
            pack_quantity = stock.pack_equivalent(medicine, qty, sale_unit) if medicine else Decimal(qty)

            # Attachments: no stock requirement. Regular lines: decrement inventory.
            if line.is_attachment:
                pass
            elif medicine is not None:
                validate_not_expired(medicine)
                try:
                    stock.deduct(medicine, qty, sale_unit)
                except stock.StockError as exc:
                    raise ValidationError({"items": [exc.message]})
                medicine.save(update_fields=stock.STOCK_FIELDS)

            purchase = Purchase.objects.create(
                pharmacy_tin=pharmacy_tin,
                medicine=medicine if not line.is_attachment else medicine,
                medicine_name=line.medicine_name,
                quantity=qty,
                sale_unit=sale_unit,
                pack_quantity=pack_quantity,
                price=price,
                total_price=Decimal(qty) * Decimal(price),
                cost_price=cost_price,
                customer_name=pending.customer_name,
                discount_percent=line.discount_percent,
                list_price=line.list_price if line.list_price is not None else line.original_price,
                rule_trigger="attachment" if line.is_attachment else line.trigger,
                sold_by=pending.created_by,
                sold_by_name=agent_display_name(pending.created_by),
            )
            created_purchases.append(purchase)

        pending.status = PendingSale.STATUS_SETTLED
        pending.save(update_fields=["status", "updated_at"])

    return PurchaseSerializer(created_purchases, many=True).data
