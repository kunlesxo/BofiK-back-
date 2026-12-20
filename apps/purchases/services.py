from decimal import Decimal

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.utils import timezone

from apps.locations.access import user_has_staff_permission
from apps.notifications.models import Notification
from apps.notifications.services import actor_label, notify_group
from apps.products.models import Product, UnitOfMeasure

from .models import PriceSubmission, Purchase, Supplier

TECHNOLOGY_ROOM_GROUP = "Technology Room"


def _require(user, codename):
    if not user_has_staff_permission(user, f"purchases.{codename}"):
        raise PermissionDenied("You do not have permission for this action.")


def _positive_int(value, field):
    try:
        number = int(value)
    except (TypeError, ValueError):
        raise ValidationError({field: "Enter a whole number."})
    if number <= 0:
        raise ValidationError({field: "Must be greater than zero."})
    return number


def _positive_money(value, field):
    try:
        amount = Decimal(str(value))
    except Exception:
        raise ValidationError({field: "Enter a valid amount."})
    if amount <= 0:
        raise ValidationError({field: "Must be greater than zero."})
    return amount.quantize(Decimal("0.01"))


def create_supplier(*, user, name, code, phone="", email=""):
    _require(user, "create_supplier")
    if not name or not str(name).strip():
        raise ValidationError({"name": "Supplier name is required."})
    if Supplier.objects.filter(code=code).exists():
        raise ValidationError({"code": "A supplier with this code already exists."})
    return Supplier.objects.create(code=code, name=name.strip(), phone=phone, email=email)


def record_purchase(*, user, supplier_id, product_id, unit_of_measure_id, quantity, total_cost, purchase_date=None):
    _require(user, "create_purchase")
    quantity = _positive_int(quantity, "quantity")
    total_cost = _positive_money(total_cost, "total_cost")

    try:
        supplier = Supplier.objects.get(pk=supplier_id, is_active=True)
    except (Supplier.DoesNotExist, ValueError, ValidationError):
        raise ValidationError({"supplier_id": "Active supplier not found."})
    try:
        product = Product.objects.get(pk=product_id)
    except (Product.DoesNotExist, ValueError, ValidationError):
        raise ValidationError({"product_id": "Product not found."})
    try:
        unit = UnitOfMeasure.objects.get(pk=unit_of_measure_id)
    except (UnitOfMeasure.DoesNotExist, ValueError, ValidationError):
        raise ValidationError({"unit_of_measure_id": "Unit of measure not found."})

    count = Purchase.objects.count() + 1
    return Purchase.objects.create(
        reference=f"PO-{timezone.localdate():%y%m%d}-{count:05d}",
        supplier=supplier,
        product=product,
        unit_of_measure=unit,
        quantity=quantity,
        total_cost=total_cost,
        purchase_date=purchase_date or timezone.localdate(),
        recorded_by=user,
    )


def submit_price(*, user, purchase_id, selling_price, note=""):
    _require(user, "submit_price")
    price = _positive_money(selling_price, "selling_price")

    with transaction.atomic():
        try:
            purchase = Purchase.objects.select_for_update().get(pk=purchase_id)
        except (Purchase.DoesNotExist, ValueError, ValidationError):
            raise ValidationError({"purchase_id": "Purchase not found."})
        if PriceSubmission.objects.filter(
            purchase=purchase, status=PriceSubmission.Status.SUBMITTED
        ).exists():
            raise ValidationError(
                "This purchase already has an active price. Withdraw it before submitting a new one."
            )
        submission = PriceSubmission.objects.create(
            purchase=purchase,
            selling_price=price,
            submitted_by=user,
            note=note,
        )
        notify_group(
            TECHNOLOGY_ROOM_GROUP,
            event_type="price_submitted",
            category=Notification.Category.INVENTORY,
            title="Price submitted for a purchase",
            message=(
                f"{actor_label(user)} submitted {price} for {purchase.reference} "
                f"({purchase.product.name}). You can now create unit codes from it."
            ),
            severity=Notification.Severity.INFO,
            actor=user,
            object_type="price_submission",
            object_id=str(submission.pk),
            metadata={"purchase": purchase.reference},
        )
    return submission


def withdraw_price(*, user, submission_id, reason):
    _require(user, "submit_price")
    if not reason or not str(reason).strip():
        raise ValidationError({"reason": "A reason is required to withdraw a price."})
    with transaction.atomic():
        try:
            submission = PriceSubmission.objects.select_for_update().get(pk=submission_id)
        except (PriceSubmission.DoesNotExist, ValueError, ValidationError):
            raise ValidationError({"submission_id": "Price submission not found."})
        if submission.status != PriceSubmission.Status.SUBMITTED:
            raise ValidationError("Only an active price can be withdrawn.")
        submission.status = PriceSubmission.Status.WITHDRAWN
        submission.withdrawn_by = user
        submission.withdrawn_at = timezone.now()
        submission.note = (submission.note + f"\nWithdrawn: {reason.strip()}").strip()
        submission.save()
    return submission
