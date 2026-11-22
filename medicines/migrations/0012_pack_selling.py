from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("medicines", "0011_assign_existing_units"),
    ]

    operations = [
        migrations.AddField(
            model_name="medicine",
            name="pack_size",
            field=models.PositiveIntegerField(default=1),
        ),
        migrations.AddField(
            model_name="medicine",
            name="loose_unit",
            field=models.CharField(blank=True, default="", max_length=24),
        ),
        migrations.AddField(
            model_name="medicine",
            name="loose_price",
            field=models.DecimalField(blank=True, decimal_places=2, max_digits=10, null=True),
        ),
        migrations.AddField(
            model_name="medicine",
            name="loose_stock",
            field=models.PositiveIntegerField(default=0),
        ),
    ]
