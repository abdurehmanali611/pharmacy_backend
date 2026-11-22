from rest_framework import serializers
from .models import Purchase

class PurchaseSerializer(serializers.ModelSerializer):
    medicine_id = serializers.IntegerField(read_only=True)
    sold_by_id = serializers.IntegerField(read_only=True)
    profit = serializers.SerializerMethodField()
    unit_name = serializers.SerializerMethodField()

    class Meta:
        model = Purchase
        fields = [
            "id",
            "pharmacy_tin",
            "medicine_id",
            "medicine_name",
            "quantity",
            "sale_unit",
            "pack_quantity",
            "unit_name",
            "price",
            "cost_price",
            "total_price",
            "customer_name",
            "discount_percent",
            "list_price",
            "rule_trigger",
            "sold_by_id",
            "sold_by_name",
            "profit",
            "created_at",
            "updated_at"
        ]
        read_only_fields = [
            "id",
            "pharmacy_tin",
            "medicine_id",
            "pack_quantity",
            "customer_name",
            "discount_percent",
            "list_price",
            "rule_trigger",
            "sold_by_id",
            "sold_by_name",
            "created_at",
            "updated_at",
        ]

    def get_profit(self, obj):
        return obj.total_price - (obj.cost_price * obj.quantity)

    def get_unit_name(self, obj):
        """What `quantity` counts: the loose unit (tablet...) or the pack unit (strip, box...)."""
        from medicines.stock import LOOSE, loose_label

        medicine = obj.medicine
        if obj.sale_unit == LOOSE:
            return loose_label(medicine) if medicine else "piece"
        return medicine.unit if medicine else "piece"
