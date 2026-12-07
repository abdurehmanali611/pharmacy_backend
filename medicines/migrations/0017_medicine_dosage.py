from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("medicines", "0016_critical_unit_any"),
    ]

    operations = [
        migrations.AddField(
            model_name="medicine",
            name="dosage",
            field=models.CharField(blank=True, default="", max_length=16),
        ),
    ]
