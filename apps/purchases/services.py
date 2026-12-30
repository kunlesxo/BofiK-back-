from decimal import Decimal

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.utils import timezone

from apps.locations.access import user_has_staff_permission
from apps.notifications.models import Notification
from apps.notifications.services import actor_label, notify_group
from apps.products.models import Product, UnitOfMeasure

from .models import (
    DEFAULT_RETAIL_MIN_QUANTITY,
    DEFAULT_WHOLESALE_MIN_QUANTITY,
    PriceSubmission,
    Purchase,
    Supplier,
)

TECHNOLOGY_ROOM_GROUP = "Technology Room"
OPERATIONS_MANAGER_GROUP = "Operations Manager"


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


def _optional_money(value, field, default):
    if value is None:
        return default
    return _positive_money(value, field)


def _check_tiers(*, retail_price, wholesale_price, retail_min, wholesale_min):
    if retail_min < 1 or wholesale_min <= retail_min:
        raise ValidationError(
            {"wholesale_min_quantity": "Wholesale must start above the retail minimum quantity."}
        )
    for field, value in (("retail_price", retail_price), ("wholesale_price", wholesale_price)):
        if value is not None and value <= 0:
            raise ValidationError({field: "Must be greater than zero."})


def _create_submission(*, user, purchase, selling_price, retail_price, wholesale_price,
                       retail_min_quantity, wholesale_min_quantity, note=""):
    """Create a price awaiting approval. The caller checks its own permission."""
    from apps.unitcodes.models import UnitCodeEvent
    from apps.unitcodes.services import record_price_event

    if PriceSubmission.objects.filter(
        purchase=purchase, status=PriceSubmission.Status.SUBMITTED
    ).exists():
        raise ValidationError(
            "This purchase already has a price awaiting approval. Withdraw it before submitting a new one."
        )
    submission = PriceSubmission.objects.create(
        purchase=purchase,
        selling_price=selling_price,
        retail_price=retail_price,
        wholesale_price=wholesale_price,
        retail_min_quantity=retail_min_quantity,
        wholesale_min_quantity=wholesale_min_quantity,
        submitted_by=user,
        note=note,
    )
    record_price_event(
        submission, UnitCodeEvent.EventType.PRICE_SUBMITTED, user,
        reason=f"Submitted for approval: base {selling_price}",
    )
    notify_group(
        OPERATIONS_MANAGER_GROUP,
        event_type="price_awaiting_approval",
        category=Notification.Category.INVENTORY,
        title="Price awaiting approval",
        message=(
            f"{actor_label(user)} submitted {selling_price} for {purchase.reference} "
            f"({purchase.product.name}). Approve it before units sell at this price."
        ),
        severity=Notification.Severity.INFO,
        actor=user,
        object_type="price_submission",
        object_id=str(submission.pk),
        metadata={"purchase": purchase.reference},
    )
    return submission


def propose_price_change(*, user, purchase, selling_price, retail_price, wholesale_price,
                         retail_min_quantity, wholesale_min_quantity, note):
    """A price change on stock already in branches. The caller checks its own permission."""
    return _create_submission(
        user=user, purchase=purchase, selling_price=selling_price, retail_price=retail_price,
        wholesale_price=wholesale_price, retail_min_quantity=retail_min_quantity,
        wholesale_min_quantity=wholesale_min_quantity, note=note,
    )


def submit_price(*, user, purchase_id, selling_price, retail_price=None, wholesale_price=None,
                 retail_min_quantity=None, wholesale_min_quantity=None, note=""):
    """Finance proposes the prices for a purchase. Nothing sells at them until an operations manager approves."""
    _require(user, "submit_price")
    price = _positive_money(selling_price, "selling_price")

    with transaction.atomic():
        try:
            purchase = Purchase.objects.select_for_update().select_related("product").get(pk=purchase_id)
        except (Purchase.DoesNotExist, ValueError, ValidationError):
            raise ValidationError({"purchase_id": "Purchase not found."})
        retail = _optional_money(retail_price, "retail_price", purchase.product.retail_price)
        wholesale = _optional_money(wholesale_price, "wholesale_price", purchase.product.wholesale_price)
        retail_min = _positive_int(
            DEFAULT_RETAIL_MIN_QUANTITY if retail_min_quantity is None else retail_min_quantity,
            "retail_min_quantity",
        )
        wholesale_min = _positive_int(
            DEFAULT_WHOLESALE_MIN_QUANTITY if wholesale_min_quantity is None else wholesale_min_quantity,
            "wholesale_min_quantity",
        )
        _check_tiers(retail_price=retail, wholesale_price=wholesale,
                     retail_min=retail_min, wholesale_min=wholesale_min)
        return _create_submission(
            user=user, purchase=purchase, selling_price=price, retail_price=retail,
            wholesale_price=wholesale, retail_min_quantity=retail_min,
            wholesale_min_quantity=wholesale_min, note=note,
        )


def _submission_for_decision(submission_id):
    try:
        return PriceSubmission.objects.select_for_update().select_related("purchase__product").get(pk=submission_id)
    except (PriceSubmission.DoesNotExist, ValueError, ValidationError):
        raise ValidationError({"submission_id": "Price submission not found."})


def approve_price(*, user, submission_id):
    """An operations manager approves a price. Open units from the purchase take it at once."""
    _require(user, "approve_price_submission")
    from apps.unitcodes.services import reprice_open_units

    with transaction.atomic():
        submission = _submission_for_decision(submission_id)
        if submission.status != PriceSubmission.Status.SUBMITTED:
            raise ValidationError("Only a price awaiting approval can be approved.")
        if submission.submitted_by_id == user.pk:
            raise ValidationError("You cannot approve a price you submitted.")
        PriceSubmission.objects.filter(
            purchase=submission.purchase, status=PriceSubmission.Status.APPROVED
        ).update(status=PriceSubmission.Status.SUPERSEDED)
        submission.status = PriceSubmission.Status.APPROVED
        submission.approved_by = user
        submission.approved_at = timezone.now()
        submission.save()
        reprice_open_units(submission=submission, actor=user)
        notify_group(
            TECHNOLOGY_ROOM_GROUP,
            event_type="unit_code_ready",
            category=Notification.Category.INVENTORY,
            title="Price approved: create the unit code",
            message=(
                f"{submission.purchase.product.name} ({submission.purchase.reference}) is approved at "
                f"{submission.selling_price}. Create its unit code and send it to the branch."
            ),
            severity=Notification.Severity.IMPORTANT,
            actor=user,
            object_type="purchase",
            object_id=str(submission.purchase_id),
        )
    return submission


def reject_price(*, user, submission_id, reason):
    _require(user, "approve_price_submission")
    if not reason or not str(reason).strip():
        raise ValidationError({"reason": "A reason is required to reject a price."})
    from apps.unitcodes.models import UnitCodeEvent
    from apps.unitcodes.services import record_price_event

    with transaction.atomic():
        submission = _submission_for_decision(submission_id)
        if submission.status != PriceSubmission.Status.SUBMITTED:
            raise ValidationError("Only a price awaiting approval can be rejected.")
        if submission.submitted_by_id == user.pk:
            raise ValidationError("You cannot reject a price you submitted. Withdraw it instead.")
        submission.status = PriceSubmission.Status.REJECTED
        submission.rejected_by = user
        submission.rejected_at = timezone.now()
        submission.rejection_reason = reason.strip()
        submission.save()
        record_price_event(
            submission, UnitCodeEvent.EventType.PRICE_REJECTED, user,
            reason=f"Rejected: {reason.strip()}",
        )
        notify_group(
            "Finance Manager",
            event_type="price_rejected",
            category=Notification.Category.INVENTORY,
            title="Price rejected",
            message=(
                f"{submission.purchase.product.name} ({submission.purchase.reference}): "
                f"the price was rejected. Reason: {reason.strip()}"
            ),
            severity=Notification.Severity.IMPORTANT,
            actor=user,
            object_type="purchase",
            object_id=str(submission.purchase_id),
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
            raise ValidationError("Only a price awaiting approval can be withdrawn.")
        submission.status = PriceSubmission.Status.WITHDRAWN
        submission.withdrawn_by = user
        submission.withdrawn_at = timezone.now()
        submission.note = (submission.note + f"\nWithdrawn: {reason.strip()}").strip()
        submission.save()
    return submission
