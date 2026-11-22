from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("sales_approvals", "0003_sale_rule_details"),
    ]

    operations = [
        migrations.AddField(
            model_name="quantitysalerule",
            name="unit",
            field=models.CharField(default="pack", max_length=8),
        ),
        migrations.AddField(
            model_name="pendingsaleline",
            name="sale_unit",
            field=models.CharField(default="pack", max_length=8),
        ),
    ]
