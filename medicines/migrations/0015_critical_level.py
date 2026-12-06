from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("medicines", "0014_more_units"),
    ]

    operations = [
        migrations.AddField(
            model_name="medicine",
            name="critical_amount",
            field=models.PositiveIntegerField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="medicine",
            name="critical_unit",
            field=models.CharField(default="pack", max_length=8),
        ),
    ]
