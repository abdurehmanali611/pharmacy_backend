from django.conf import settings
from django.db import models

from suppliers.models import Supplier

class Medicine(models.Model):
    pharmacy_tin = models.CharField(max_length=50)
    supplier = models.ForeignKey(
        Supplier,
        on_delete=models.SET_NULL,
        related_name="medicines",
        null=True,
        blank=True,
    )
    name = models.CharField(max_length=255)
    category = models.CharField(max_length=64, blank=True, default="")
    price = models.DecimalField(max_digits=10, decimal_places=2)
    cost = models.DecimalField(max_digits=10, decimal_places=2, default=0.00)
    UNIT_CHOICES = [
        ("litre", "Litre"),
        ("kilogram", "Kilogram"),
        ("piece", "Piece"),
        ("packet", "Packet"),
        ("box", "Box"),
        ("dozen", "Dozen"),
        ("tin", "Tin"),
        ("each", "Each"),
        ("strip", "Strip"),
        ("bottle", "Bottle"),
        ("tube", "Tube"),
        ("ampoule", "Ampoule"),
        ("vial", "Vial"),
        ("bag", "Bag"),
        ("roll", "Roll"),
        ("other", "Other"),
    ]
    # Dosage form / route (syrup, tab, IM, IV...). Optional.
    dosage = models.CharField(max_length=16, blank=True, default="")
    quantity = models.PositiveIntegerField(default=0)
    unit = models.CharField(max_length=16, choices=UNIT_CHOICES, default="piece")
    received_quantity = models.PositiveIntegerField(default=0)
    # Packs of `quantity` the pharmacist has stocked out to the dispensary; only these can be
    # sold. The rest (`quantity - dispensary_quantity`) is still in the store.
    dispensary_quantity = models.PositiveIntegerField(default=0)
    # Optional split selling: a pack (strip, box...) holds `pack_size` loose units (tablets...).
    # `quantity` always counts whole packs; `loose_stock` is what is left of an opened pack.
    pack_size = models.PositiveIntegerField(default=1)
    loose_unit = models.CharField(max_length=24, blank=True, default="")
    loose_price = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    loose_stock = models.PositiveIntegerField(default=0)
    # Critical level: the medicine is flagged once stock is at or below this amount.
    # `critical_unit` is the unit it is counted in (any unit name); the loose unit counts loose
    # units, anything else counts whole packs. Empty means "the medicine's own unit".
    critical_amount = models.PositiveIntegerField(null=True, blank=True)
    critical_unit = models.CharField(max_length=16, blank=True, default="")
    paid_amount = models.DecimalField(max_digits=12, decimal_places=2, default=0.00)
    batch_number = models.CharField(max_length=255, blank=True, default="")
    expiry_date = models.DateField(null=True, blank=True)
    description = models.TextField()
    image_url = models.URLField(blank=True, null=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]
    
    def __str__(self):
        return f"{self.name} ({self.pharmacy_tin})"


class StockLoss(models.Model):
    """Audit record for stock removed: damaged/wasted, or recalled back to the supplier."""

    KIND_DAMAGED_WASTED = "damaged_wasted"
    KIND_RECALL = "recall"
    KIND_CHOICES = [
        (KIND_DAMAGED_WASTED, "Damaged / wasted"),
        (KIND_RECALL, "Recall"),
    ]

    pharmacy_tin = models.CharField(max_length=50, db_index=True)
    medicine = models.ForeignKey(
        Medicine,
        on_delete=models.SET_NULL,
        related_name="stock_losses",
        null=True,
        blank=True,
    )
    medicine_name = models.CharField(max_length=255)
    batch_number = models.CharField(max_length=255, blank=True, default="")
    kind = models.CharField(max_length=16, choices=KIND_CHOICES, default=KIND_DAMAGED_WASTED)
    quantity = models.PositiveIntegerField()
    cost_price = models.DecimalField(max_digits=10, decimal_places=2, default=0.00)
    note = models.CharField(max_length=500, blank=True, default="")
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="stock_losses_recorded",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.kind} {self.medicine_name} x{self.quantity} ({self.pharmacy_tin})"


class StockOut(models.Model):
    """One movement of packs from the store to the dispensary."""

    pharmacy_tin = models.CharField(max_length=50, db_index=True)
    medicine = models.ForeignKey(
        Medicine,
        on_delete=models.SET_NULL,
        related_name="stock_outs",
        null=True,
        blank=True,
    )
    # Copied at the time of the movement so the history survives edits and deletion.
    medicine_name = models.CharField(max_length=255)
    batch_number = models.CharField(max_length=255, blank=True, default="")
    unit = models.CharField(max_length=16, blank=True, default="")
    quantity = models.PositiveIntegerField()
    note = models.CharField(max_length=500, blank=True, default="")
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="stock_outs_recorded",
    )
    created_by_name = models.CharField(max_length=255, blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-id"]

    def __str__(self):
        return f"{self.medicine_name} x{self.quantity} ({self.pharmacy_tin})"


class CreditPayment(models.Model):
    """
    One payment made against a credit stock line.

    Medicine.paid_amount always equals what was paid up front plus every payment recorded here,
    so editing a payment changes the totals everywhere, and deleting it returns them to what
    they were before the payment existed.
    """

    pharmacy_tin = models.CharField(max_length=50, db_index=True)
    medicine = models.ForeignKey(
        Medicine,
        on_delete=models.CASCADE,
        related_name="credit_payments",
    )
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    fully_paid = models.BooleanField(default=False)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="credit_payments_recorded",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.amount} on {self.medicine_id} ({self.pharmacy_tin})"
