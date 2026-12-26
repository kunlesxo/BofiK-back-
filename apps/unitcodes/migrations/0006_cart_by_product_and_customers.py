import django.db.models.deletion
from django.db import migrations, models


def copy_product_from_unit(apps, schema_editor):
    """Each open cart line moves from a unit code to its product. Two lines for one product are merged."""
    SalesCartLine = apps.get_model("unitcodes", "SalesCartLine")
    seen = {}
    for line in SalesCartLine.objects.select_related("unit_code").order_by("id"):
        key = (line.cart_id, line.unit_code.product_id)
        if key in seen:
            keeper = seen[key]
            keeper.quantity += line.quantity
            keeper.save(update_fields=["quantity"])
            line.delete()
            continue
        line.product_id = line.unit_code.product_id
        line.save(update_fields=["product"])
        seen[key] = line


class Migration(migrations.Migration):

    dependencies = [
        ("accounts", "0005_directorbootstrap_directorinvitation"),
        ("products", "0004_product_retail_price_product_wholesale_price"),
        ("unitcodes", "0005_salesorderline_pricing_tier_and_more"),
    ]

    operations = [
        migrations.AddField(
            model_name="salescart",
            name="customer",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="unit_sales_carts",
                to="accounts.customerprofile",
            ),
        ),
        migrations.AddField(
            model_name="salesorder",
            name="customer",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="unit_sales_orders",
                to="accounts.customerprofile",
            ),
        ),
        migrations.AddField(
            model_name="salescartline",
            name="product",
            field=models.ForeignKey(
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="cart_lines",
                to="products.product",
            ),
        ),
        migrations.RunPython(copy_product_from_unit, migrations.RunPython.noop),
        migrations.RemoveConstraint(
            model_name="salescartline",
            name="one_cart_line_per_code",
        ),
        migrations.RemoveField(
            model_name="salescartline",
            name="unit_code",
        ),
        migrations.AlterField(
            model_name="salescartline",
            name="product",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT,
                related_name="cart_lines",
                to="products.product",
            ),
        ),
        migrations.AddConstraint(
            model_name="salescartline",
            constraint=models.UniqueConstraint(
                fields=("cart", "product"),
                name="one_cart_line_per_product",
            ),
        ),
    ]
