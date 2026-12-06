from django.db import migrations

CATEGORY_MAP = {
    "pain_fever": "analgesics",
    "antibiotics": "antibiotics",
    "malaria": "antibiotics",
    "deworming": "anti_helminthic",
    "diarrhea_ors": "git_drugs",
    "stomach_acid_ulcer": "git_drugs",
    "allergy": "respiratory",
    "cough_cold": "respiratory",
    "asthma": "respiratory",
    "hypertension": "hypertensive_diabetics",
    "diabetes": "hypertensive_diabetics",
    "family_planning": "hormonal",
    "pregnancy": "hormonal",
    "skin": "dermatology",
    "fungal": "anti_fungal",
    "eye_ear": "ophthalmology",
    "vitamins": "vitamins_minerals",
    "other": "medical_supplies",
    "": "",
}

LOOSE_UNIT_MAP = {"capsule": "strip", "ml": "bottle", "gram": "tube"}


def remap(apps, schema_editor):
    Medicine = apps.get_model("medicines", "Medicine")
    for old, new in CATEGORY_MAP.items():
        if old and old != new:
            Medicine.objects.filter(category=old).update(category=new)
    for old, new in LOOSE_UNIT_MAP.items():
        Medicine.objects.filter(loose_unit=old).update(loose_unit=new)


class Migration(migrations.Migration):

    dependencies = [
        ("medicines", "0012_pack_selling"),
    ]

    operations = [
        migrations.RunPython(remap, migrations.RunPython.noop),
    ]
