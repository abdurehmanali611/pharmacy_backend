from django.db import migrations, models


def to_unit_names(apps, schema_editor):
    Medicine = apps.get_model("medicines", "Medicine")
    for medicine in Medicine.objects.exclude(critical_amount__isnull=True):
        if medicine.critical_unit == "loose":
            medicine.critical_unit = medicine.loose_unit or ""
        elif medicine.critical_unit == "pack":
            medicine.critical_unit = ""
        else:
            continue
        medicine.save(update_fields=["critical_unit"])
    Medicine.objects.filter(critical_unit__in=["pack", "loose"]).update(critical_unit="")


class Migration(migrations.Migration):

    dependencies = [
        ("medicines", "0015_critical_level"),
    ]

    operations = [
        migrations.AlterField(
            model_name="medicine",
            name="critical_unit",
            field=models.CharField(blank=True, default="", max_length=16),
        ),
        migrations.RunPython(to_unit_names, migrations.RunPython.noop),
    ]
