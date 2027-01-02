from django.db import migrations


class Migration(migrations.Migration):

    dependencies = [
        ('unitcodes', '0007_unitcode_receipt_driver_and_plate'),
    ]

    operations = [
        migrations.RunSQL(
            "ALTER TABLE unitcodes_salescart DROP COLUMN IF EXISTS channel; "
            "ALTER TABLE unitcodes_salesorder DROP COLUMN IF EXISTS channel;",
            reverse_sql=migrations.RunSQL.noop,
        ),
    ]
