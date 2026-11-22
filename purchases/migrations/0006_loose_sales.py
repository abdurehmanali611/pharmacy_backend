from django.db import migrations, models
from django.db.models import F


def backfill_pack_quantity(apps, schema_editor):
    Purchase = apps.get_model("purchases", "Purchase")
    Purchase.objects.update(pack_quantity=F("quantity"))


class Migration(migrations.Migration):

    dependencies = [
        ("purchases", "0005_sales_agents"),
    ]

    operations = [
        migrations.AddField(
            model_name="purchase",
            name="sale_unit",
            field=models.CharField(default="pack", max_length=8),
        ),
        migrations.AddField(
            model_name="purchase",
            name="pack_quantity",
            field=models.DecimalField(decimal_places=4, default=0, max_digits=12),
        ),
        migrations.AlterField(
            model_name="purchase",
            name="cost_price",
            field=models.DecimalField(decimal_places=4, default=0.0, max_digits=10),
        ),
        migrations.RunPython(backfill_pack_quantity, migrations.RunPython.noop),
    ]
