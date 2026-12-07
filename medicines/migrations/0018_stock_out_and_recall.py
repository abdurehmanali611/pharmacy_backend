from django.db import migrations, models


class Migration(migrations.Migration):
    """Existing stock starts in the store: it has to be stocked out before it can be sold."""

    dependencies = [
        ("medicines", "0017_medicine_dosage"),
    ]

    operations = [
        migrations.AddField(
            model_name="medicine",
            name="dispensary_quantity",
            field=models.PositiveIntegerField(default=0),
        ),
        migrations.AlterField(
            model_name="stockloss",
            name="kind",
            field=models.CharField(
                choices=[("damaged_wasted", "Damaged / wasted"), ("recall", "Recall")],
                default="damaged_wasted",
                max_length=16,
            ),
        ),
    ]
