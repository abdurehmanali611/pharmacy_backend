import re

from django.db import migrations

# Best-guess unit for medicines registered before the "unit" field existed.
# Checked in order; the first match wins, everything else stays "piece".
RULES = [
    ("dozen", re.compile(r"\bdozen\b", re.I)),
    ("kilogram", re.compile(r"\b\d*\s?kg\b|\bkilogram", re.I)),
    ("box", re.compile(r"\bbox(es)?\b|\bcarton\b", re.I)),
    ("packet", re.compile(r"\b(sachet|packet|pack|strip|blister|ors)\b", re.I)),
    (
        "litre",
        re.compile(
            r"\b(syrup|suspension|solution|infusion|saline|lotion|mouthwash|elixir|tonic|drops?|litre|liter)\b|\b\d+\s?(ml|l)\b",
            re.I,
        ),
    ),
]


def guess_unit(name, category):
    text = name or ""
    for unit, pattern in RULES:
        if pattern.search(text):
            # eye / ear drops are sold as single bottles
            if unit == "litre" and category == "eye_ear":
                return "piece"
            return unit
    if category == "diarrhea_ors":
        return "packet"
    return "piece"


def assign_units(apps, schema_editor):
    Medicine = apps.get_model("medicines", "Medicine")
    for medicine in Medicine.objects.all().iterator():
        unit = guess_unit(medicine.name, medicine.category)
        if unit != medicine.unit:
            medicine.unit = unit
            medicine.save(update_fields=["unit"])


class Migration(migrations.Migration):

    dependencies = [
        ("medicines", "0010_medicine_unit"),
    ]

    operations = [
        migrations.RunPython(assign_units, migrations.RunPython.noop),
    ]
