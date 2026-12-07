from rest_framework import serializers

from suppliers.models import Supplier

from .models import Invoice


class InvoiceSerializer(serializers.ModelSerializer):
    supplier_id = serializers.PrimaryKeyRelatedField(
        source="supplier",
        queryset=Supplier.objects.none(),
        allow_null=False,
        required=True,
        write_only=True,
    )
    selected_supplier_id = serializers.IntegerField(source="supplier.id", read_only=True)
    supplier_name = serializers.CharField(source="supplier.supplier_name", read_only=True)

    class Meta:
        model = Invoice
        fields = [
            "id",
            "pharmacy_tin",
            "supplier_id",
            "selected_supplier_id",
            "supplier_name",
            "invoice_number",
            "invoice_date",
            "invoice_amount",
            "invoice_status",
            "invoice_type",
            "invoice_payment_method",
            "invoice_image",
            "created_at",
            "updated_at",
        ]
        read_only_fields = ["id", "pharmacy_tin", "created_at", "updated_at"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        request = self.context.get("request")
        pharmacy_tin = getattr(getattr(request, "user", None), "profile", None)
        pharmacy_tin = getattr(pharmacy_tin, "pharmacy_tin", "")
        self.fields["supplier_id"].queryset = Supplier.objects.filter(pharmacy_tin=pharmacy_tin)

    def validate(self, attrs):
        supplier = attrs.get("supplier")
        if supplier is None and self.instance is not None:
            supplier = self.instance.supplier

        if supplier is None:
            raise serializers.ValidationError({"supplier_id": ["Please select a supplier."]})

        # A credit invoice has no payment method yet; a paid one cannot be paid "by credit".
        status = attrs.get("invoice_status", getattr(self.instance, "invoice_status", None))
        method = attrs.get("invoice_payment_method", getattr(self.instance, "invoice_payment_method", None))
        if status == "unpaid":
            attrs["invoice_payment_method"] = "Credit"
        elif method == "Credit":
            raise serializers.ValidationError(
                {"invoice_payment_method": ["Choose Cash, Bank or Telebirr for a paid invoice."]}
            )

        return attrs
