"""
Procurement chain: purchase order, goods receipt, supplier invoice matching, and the
purchase record that Finance and the Technology room work from once an invoice is approved.
"""

from decimal import Decimal

from django.conf import settings
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.utils import timezone

from apps.locations.access import user_can_access_location, user_has_staff_permission
from apps.locations.models import OrganizationalLocation
from apps.notifications.models import Notification
from apps.notifications.services import notify_group
from apps.products.models import Product, UnitOfMeasure

from .models import (
    Purchase,
    PurchaseOrder,
    PurchaseOrderLine,
    Supplier,
    SupplierInvoice,
    SupplierInvoiceLine,
)

TECHNOLOGY_ROOM_GROUP = "Technology Room"


def _notify_technology_room_approved(order, actor):
    notify_group(
        TECHNOLOGY_ROOM_GROUP,
        event_type="purchase_order_approved",
        category=Notification.Category.INVENTORY,
        title="Purchase order approved",
        message=(
            f"{order.reference} to {order.supplier.name} for {order.location.code} is approved. "
            "Expect the goods to be counted in."
        ),
        actor=actor,
        object_type="purchase_order",
        object_id=str(order.pk),
    )


def _require(user, codename):
    if not user_has_staff_permission(user, f"purchases.{codename}"):
        raise PermissionDenied("You do not have permission for this action.")


def _money(value, field):
    try:
        amount = Decimal(str(value)).quantize(Decimal("0.01"))
    except Exception:
        raise ValidationError({field: "Enter a valid amount."})
    if amount <= 0:
        raise ValidationError({field: "Must be greater than zero."})
    return amount


def _limit():
    return Decimal(str(getattr(settings, "PROCUREMENT_APPROVAL_LIMIT", 5000000)))


def _new_reference(prefix):
    import secrets
    while True:
        candidate = f"{prefix}-{timezone.localdate():%y%m%d}-{secrets.token_hex(2).upper()}"
        if not PurchaseOrder.objects.filter(reference=candidate).exists():
            return candidate


def create_purchase_order(*, user, supplier_id, location_id, lines):
    _require(user, "create_purchase_order")
    if not lines:
        raise ValidationError({"lines": "Add at least one product."})
    try:
        supplier = Supplier.objects.get(pk=supplier_id, is_active=True)
    except (Supplier.DoesNotExist, ValueError, ValidationError):
        raise ValidationError({"supplier_id": "Active supplier not found."})
    try:
        location = OrganizationalLocation.objects.get(pk=location_id)
    except (OrganizationalLocation.DoesNotExist, ValueError, ValidationError):
        raise ValidationError({"location_id": "Location not found."})

    prepared = []
    total = Decimal("0.00")
    for line in lines:
        try:
            quantity = int(line.get("quantity"))
        except (TypeError, ValueError):
            raise ValidationError({"lines": "Each line needs a whole-number quantity."})
        if quantity <= 0:
            raise ValidationError({"lines": "Quantities must be greater than zero."})
        price = _money(line.get("unit_price"), "unit_price")
        product = Product.objects.get(pk=line.get("product_id"))
        unit = UnitOfMeasure.objects.get(pk=line.get("unit_of_measure_id"))
        line_total = (price * quantity).quantize(Decimal("0.01"))
        total += line_total
        prepared.append((product, unit, quantity, price, line_total))

    needs_approval = total > _limit()
    with transaction.atomic():
        order = PurchaseOrder.objects.create(
            reference=_new_reference("POR"),
            supplier=supplier,
            location=location,
            status=PurchaseOrder.Status.AWAITING_APPROVAL if needs_approval else PurchaseOrder.Status.APPROVED,
            total_amount=total,
            created_by=user,
        )
        for product, unit, quantity, price, line_total in prepared:
            PurchaseOrderLine.objects.create(
                order=order, product=product, unit_of_measure=unit,
                quantity_ordered=quantity, unit_price=price, line_total=line_total,
            )
        if needs_approval:
            notify_group(
                "Finance Manager",
                event_type="purchase_order_needs_approval",
                category=Notification.Category.INVENTORY,
                title="Purchase order needs approval",
                message=f"{order.reference} to {supplier.name} is {total}, above the approval limit.",
                severity=Notification.Severity.IMPORTANT,
                actor=user,
                object_type="purchase_order",
                object_id=str(order.pk),
            )
        else:
            _notify_technology_room_approved(order, user)
    return order


def approve_purchase_order(*, user, order_id):
    _require(user, "approve_purchase_order")
    with transaction.atomic():
        order = PurchaseOrder.objects.select_for_update().get(pk=order_id)
        if order.status != PurchaseOrder.Status.AWAITING_APPROVAL:
            raise ValidationError("Only an order awaiting approval can be approved.")
        if order.created_by_id == user.pk:
            raise PermissionDenied("The person who raised the order cannot approve it.")
        order.status = PurchaseOrder.Status.APPROVED
        order.approved_by = user
        order.approved_at = timezone.now()
        order.save()
        _notify_technology_room_approved(order, user)
    return order


def record_goods_receipt(*, user, order_id, received):
    """Count goods in against an order, at the site the order was placed for."""
    _require(user, "record_goods_receipt")
    with transaction.atomic():
        order = PurchaseOrder.objects.select_for_update().select_related("location").get(pk=order_id)
        if not user_can_access_location(user, order.location, allow_global_view=False):
            raise PermissionDenied("Goods are received at the site the order was placed for.")
        if order.status not in (PurchaseOrder.Status.APPROVED, PurchaseOrder.Status.PARTLY_RECEIVED):
            raise ValidationError("This order is not open for receiving.")
        lines = {str(line.pk): line for line in order.lines.select_for_update()}
        for item in received:
            line = lines.get(str(item.get("order_line_id")))
            if line is None:
                raise ValidationError({"lines": "A line does not belong to this order."})
            try:
                qty = int(item.get("quantity_received"))
            except (TypeError, ValueError):
                raise ValidationError({"lines": "Enter a whole number for each line."})
            if qty < 0 or line.quantity_received + qty > line.quantity_ordered:
                raise ValidationError({"lines": f"{line.product.name}: more than was ordered."})
            line.quantity_received += qty
            line.save()
        done = all(line.quantity_received >= line.quantity_ordered for line in lines.values())
        order.status = PurchaseOrder.Status.RECEIVED if done else PurchaseOrder.Status.PARTLY_RECEIVED
        order.save()
        notify_group(
            TECHNOLOGY_ROOM_GROUP,
            event_type="goods_received",
            category=Notification.Category.INVENTORY,
            title="Goods received" if done else "Goods part received",
            message=(
                f"{order.reference} from {order.supplier.name} at {order.location.code}: "
                "create unit codes for the items that arrived."
            ),
            actor=user,
            object_type="purchase_order",
            object_id=str(order.pk),
        )
    return order


def _tolerance_qty():
    return Decimal(str(getattr(settings, "PROCUREMENT_QUANTITY_TOLERANCE", 0.0)))


def _tolerance_price():
    return Decimal(str(getattr(settings, "PROCUREMENT_PRICE_TOLERANCE", 0.01)))


def record_supplier_invoice(*, user, order_id, invoice_number, lines):
    """Record the supplier's invoice and match it to what was ordered and received."""
    _require(user, "record_supplier_invoice")
    if not str(invoice_number or "").strip():
        raise ValidationError({"invoice_number": "The supplier's invoice number is required."})
    with transaction.atomic():
        order = PurchaseOrder.objects.select_for_update().select_related("supplier").get(pk=order_id)
        if SupplierInvoice.objects.filter(supplier=order.supplier, invoice_number=invoice_number.strip()).exists():
            raise ValidationError({"invoice_number": "This supplier has already invoiced under this number."})

        issues = []
        total = Decimal("0.00")
        prepared = []
        by_line = {str(line.pk): line for line in order.lines.all()}
        for item in lines:
            line = by_line.get(str(item.get("order_line_id")))
            if line is None:
                raise ValidationError({"lines": "A line does not belong to this order."})
            try:
                qty = int(item.get("quantity_invoiced"))
            except (TypeError, ValueError):
                raise ValidationError({"lines": "Enter a whole number for each invoiced quantity."})
            price = _money(item.get("unit_price"), "unit_price")
            line_total = (price * qty).quantize(Decimal("0.01"))
            total += line_total

            allowed = Decimal(line.quantity_received) * _tolerance_qty()
            if abs(Decimal(qty) - Decimal(line.quantity_received)) > allowed:
                issues.append(f"{line.product.name}: invoiced {qty}, received {line.quantity_received}")
            if abs(price - line.unit_price) / line.unit_price > _tolerance_price():
                issues.append(f"{line.product.name}: price {price} against ordered {line.unit_price}")
            prepared.append((line, qty, price, line_total))

        status = SupplierInvoice.Status.DISPUTED if issues else SupplierInvoice.Status.MATCHED
        invoice = SupplierInvoice.objects.create(
            supplier=order.supplier, order=order, invoice_number=invoice_number.strip(),
            total_amount=total, status=status, recorded_by=user,
            match_notes="; ".join(issues),
        )
        for line, qty, price, line_total in prepared:
            SupplierInvoiceLine.objects.create(
                invoice=invoice, order_line=line, quantity_invoiced=qty,
                unit_price=price, line_total=line_total,
            )
        if issues:
            notify_group(
                "Finance Manager",
                event_type="invoice_disputed",
                category=Notification.Category.INVENTORY,
                title="Supplier invoice does not match",
                message=f"{order.supplier.name} invoice {invoice.invoice_number}: {invoice.match_notes}",
                severity=Notification.Severity.IMPORTANT,
                actor=user,
                object_type="supplier_invoice",
                object_id=str(invoice.pk),
            )
    return invoice


def approve_supplier_invoice(*, user, invoice_id):
    """Approve a matched invoice. Creates the purchase records that the unit codes are costed from."""
    _require(user, "approve_supplier_invoice")
    with transaction.atomic():
        invoice = SupplierInvoice.objects.select_for_update().select_related("order", "supplier").get(pk=invoice_id)
        if invoice.status != SupplierInvoice.Status.MATCHED:
            raise ValidationError("Only a matched invoice can be approved. Resolve the dispute first.")
        if invoice.recorded_by_id == user.pk:
            raise PermissionDenied("The person who recorded the invoice cannot approve it.")
        today = timezone.localdate()
        waiting_for_price = []
        for line in invoice.lines.select_related("order_line__product", "order_line__unit_of_measure"):
            if line.quantity_invoiced <= 0:
                continue
            purchase = Purchase.objects.create(
                reference=f"{invoice.order.reference}-{str(line.pk)[:6].upper()}",
                supplier=invoice.supplier,
                product=line.order_line.product,
                unit_of_measure=line.order_line.unit_of_measure,
                quantity=line.quantity_invoiced,
                total_cost=line.line_total,
                purchase_date=today,
                recorded_by=user,
            )
            waiting_for_price.append(f"{line.order_line.product.name} ({purchase.reference})")
        if waiting_for_price:
            notify_group(
                "Finance Manager",
                event_type="purchase_needs_price",
                category=Notification.Category.INVENTORY,
                title="Delivery needs a selling price",
                message=f"Invoice from {invoice.supplier.name} is approved. Set the selling price for: "
                        + ", ".join(waiting_for_price) + ".",
                severity=Notification.Severity.IMPORTANT,
                actor=user,
                object_type="supplier_invoice",
                object_id=str(invoice.pk),
            )
        invoice.status = SupplierInvoice.Status.APPROVED
        invoice.approved_by = user
        invoice.approved_at = timezone.now()
        invoice.save()
        notify_group(
            TECHNOLOGY_ROOM_GROUP,
            event_type="stock_ready",
            category=Notification.Category.INVENTORY,
            title="Stock ready for unit codes",
            message=(
                f"Invoice {invoice.invoice_number} for {invoice.order.reference} is approved. "
                "The items can now be made into unit codes."
            ),
            actor=user,
            object_type="supplier_invoice",
            object_id=str(invoice.pk),
        )
    return invoice
def resolve_disputed_invoice(*, user, invoice_id, resolution_note):
    """
    Allows a Finance Manager to override a DISPUTED invoice and mark it as MATCHED.
    This is used when the discrepancy is understood and accepted 
    (e.g., the supplier gave a small discount, or short-delivered with our consent).
    """
    _require(user, "approve_supplier_invoice") # Only approvers can resolve disputes
    
    if not str(resolution_note or "").strip():
        raise ValidationError({"resolution_note": "You must provide a reason for overriding the dispute."})

    with transaction.atomic():
        invoice = SupplierInvoice.objects.select_for_update().select_related("order", "supplier").get(pk=invoice_id)
        
        if invoice.status != SupplierInvoice.Status.DISPUTED:
            raise ValidationError("Only a disputed invoice can be resolved.")
            
        # Log the resolution reason
        invoice.match_notes = f"RESOLVED BY {user.email}: {resolution_note.strip()}\n---\nOriginal Issues:\n{invoice.match_notes}"
        invoice.status = SupplierInvoice.Status.MATCHED
        invoice.save()

        notify_group(
            "Owner / Director", # Alert leadership of overrides
            event_type="invoice_dispute_resolved",
            category=Notification.Category.INVENTORY,
            severity=Notification.Severity.IMPORTANT,
            title="Disputed invoice overridden",
            message=f"{user.email} resolved a dispute on {invoice.supplier.name} invoice {invoice.invoice_number}. Reason: {resolution_note}",
            actor=user,
            object_type="supplier_invoice",
            object_id=str(invoice.pk),
        )
        
    return invoice