from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("medicines", "0013_new_categories_and_loose_units"),
    ]

    operations = [
        migrations.AlterField(
            model_name="medicine",
            name="unit",
            field=models.CharField(
                choices=[
                    ("litre", "Litre"),
                    ("kilogram", "Kilogram"),
                    ("piece", "Piece"),
                    ("packet", "Packet"),
                    ("box", "Box"),
                    ("dozen", "Dozen"),
                    ("tin", "Tin"),
                    ("each", "Each"),
                    ("strip", "Strip"),
                    ("bottle", "Bottle"),
                    ("tube", "Tube"),
                    ("ampoule", "Ampoule"),
                    ("vial", "Vial"),
                    ("bag", "Bag"),
                    ("roll", "Roll"),
                    ("other", "Other"),
                ],
                default="piece",
                max_length=16,
            ),
        ),
    ]
