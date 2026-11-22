from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("medicines", "0009_creditpayment"),
    ]

    operations = [
        migrations.AddField(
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
                    ("other", "Other"),
                ],
                default="piece",
                max_length=16,
            ),
        ),
    ]
