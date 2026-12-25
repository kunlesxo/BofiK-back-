import hashlib
import hmac
import uuid
from decimal import Decimal, InvalidOperation

from django.conf import settings
from django.core.cache import cache
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.utils import timezone

from apps.locations.access import user_has_staff_permission
from apps.notifications.models import Notification
from apps.notifications.services import notify_directors, notify_group, notify_location_group
from apps.unitcodes.models import SalesOrder
from apps.unitcodes.receipts import queue_receipt_email

from .models import Payment, ReconciliationRun, VirtualAccount
from .providers import get_provider

FINANCE_GROUP = "Finance Manager"


def _require(user, codename):
    if not user_has_staff_permission(user, f"payments.{codename}"):
        raise PermissionDenied("You do not have permission for this action.")


def _amount(value):
    try:
        amount = Decimal(str(value)).quantize(Decimal("0.01"))
    except (InvalidOperation, TypeError, ValueError):
        raise ValidationError({"amount": "Invalid amount."})
    if amount <= 0:
        raise ValidationError({"amount": "Amount must be greater than zero."})
    return amount


def verify_signature(body, signature):
    """HMAC-SHA256 of the raw request body. Rejects everything if no secret is set."""
    secret = getattr(settings, "PAYMENT_WEBHOOK_SECRET", "")
    if not secret or not signature:
        return False
    expected = hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature.strip().lower())


def issue_virtual_account(order):
    if VirtualAccount.objects.filter(order=order).exists():
        return order.virtual_account
    details = get_provider().issue_account(order)
    return VirtualAccount.objects.create(order=order, **details)


def _recalculate(order):
    was_paid = order.payment_status == SalesOrder.PaymentStatus.PAID
    now = timezone.now()
    if order.amount_paid >= order.total_amount:
        order.payment_status = SalesOrder.PaymentStatus.PAID
        if order.paid_at is None:
            order.paid_at = now
    elif order.amount_paid > 0:
        order.payment_status = SalesOrder.PaymentStatus.PARTIAL
        order.paid_at = None
    else:
        order.payment_status = SalesOrder.PaymentStatus.UNPAID
        order.paid_at = None
    order.save()
    if order.payment_status == SalesOrder.PaymentStatus.PAID and not was_paid:
        queue_receipt_email(order.pk)


def _credit_order(order, amount):
    order.amount_paid = order.amount_paid + amount
    _recalculate(order)


def _reverse_order(order, amount):
    order.amount_paid = max(Decimal("0.00"), order.amount_paid - amount)
    _recalculate(order)
    if order.status == SalesOrder.Status.RELEASED and order.payment_status != SalesOrder.PaymentStatus.PAID:
        notify_directors(
            event_type="payment_reversed_after_release",
            category=Notification.Category.SECURITY,
            title="Payment reversed after goods were released",
            message=(
                f"The bank reversed a payment on {order.reference}, but the goods were already released. "
                "Finance must recover the amount."
            ),
            severity=Notification.Severity.CRITICAL,
            object_type="sales_order",
            object_id=str(order.pk),
            metadata={"reference": order.reference, "amount_paid": str(order.amount_paid)},
        )


def process_bank_event(event):
    """Apply one bank event. Safe to call twice for the same provider reference."""
    kind = event.get("type")
    reference = str(event.get("provider_reference", "")).strip()
    if not reference:
        raise ValidationError({"provider_reference": "Missing provider reference."})

    with transaction.atomic():
        if kind == "credit":
            if Payment.objects.filter(provider_reference=reference).exists():
                return {"result": "duplicate"}
            amount = _amount(event.get("amount"))
            account_number = str(event.get("account_number", "")).strip()
            account = (
                VirtualAccount.objects.select_for_update()
                .select_related("order")
                .filter(account_number=account_number, status=VirtualAccount.Status.ACTIVE)
                .first()
            )
            if account:
                payment = Payment.objects.create(
                    provider_reference=reference,
                    amount=amount,
                    account_number=account_number,
                    status=Payment.Status.MATCHED,
                    order=account.order,
                    virtual_account=account,
                    raw=event,
                )
                _credit_order(account.order, amount)
                if account.order.payment_status == SalesOrder.PaymentStatus.PAID:
                    notify_location_group(
                        account.order.location,
                        "Stock Officer",
                        event_type="order_paid_ready_for_release",
                        category=Notification.Category.INVENTORY,
                        title="Payment confirmed: ready to release",
                        message=f"{account.order.reference} for {account.order.customer_name} is paid. Release the goods.",
                        severity=Notification.Severity.IMPORTANT,
                        object_type="sales_order",
                        object_id=str(account.order.pk),
                        metadata={"reference": account.order.reference},
                    )
                return {"result": "matched", "order": account.order.reference, "payment": str(payment.pk)}

            payment = Payment.objects.create(
                provider_reference=reference,
                amount=amount,
                account_number=account_number,
                status=Payment.Status.UNMATCHED,
                raw=event,
            )
            notify_group(
                FINANCE_GROUP,
                event_type="payment_unmatched",
                category=Notification.Category.INVENTORY,
                title="Payment waiting to be matched",
                message=f"A credit of {amount} ({reference}) could not be matched to an order.",
                severity=Notification.Severity.IMPORTANT,
                object_type="payment",
                object_id=str(payment.pk),
                metadata={"reference": reference},
            )
            return {"result": "unmatched", "payment": str(payment.pk)}

        if kind == "reversal":
            original_reference = str(event.get("original_provider_reference", "")).strip()
            original = Payment.objects.select_for_update().filter(provider_reference=original_reference).first()
            if original is None:
                raise ValidationError({"original_provider_reference": "No payment with that reference."})
            if original.status == Payment.Status.REVERSED:
                return {"result": "duplicate"}
            original.status = Payment.Status.REVERSED
            original.save()
            if original.order_id:
                _reverse_order(SalesOrder.objects.select_for_update().get(pk=original.order_id), original.amount)
            return {"result": "reversed", "payment": str(original.pk)}

    raise ValidationError({"type": "Unknown event type."})


def match_payment(*, user, payment_id, sales_order_reference):
    """Finance attaches an unmatched credit to an order that is still awaiting release."""
    _require(user, "match_payments")
    with transaction.atomic():
        try:
            payment = Payment.objects.select_for_update().get(pk=payment_id)
        except (Payment.DoesNotExist, ValueError, ValidationError):
            raise ValidationError({"payment_id": "Payment not found."})
        if payment.status != Payment.Status.UNMATCHED:
            raise ValidationError("Only an unmatched payment can be matched by hand.")
        try:
            order = SalesOrder.objects.select_for_update().get(reference=sales_order_reference)
        except SalesOrder.DoesNotExist:
            raise ValidationError({"sales_order_reference": "Order not found."})
        if order.status != SalesOrder.Status.PENDING:
            raise ValidationError("Payments can only be matched to an order awaiting release.")

        payment.status = Payment.Status.MATCHED
        payment.order = order
        payment.matched_by = user
        payment.save()
        _credit_order(order, payment.amount)
    return payment


def reconcile(*, user, run_date, statement_lines):
    """Compare the bank statement for a day with the payments matched that day."""
    _require(user, "reconcile_payments")

    statement = {}
    for line in statement_lines:
        reference = str(line.get("provider_reference", "")).strip()
        if not reference:
            raise ValidationError({"lines": "Every statement line needs a provider reference."})
        statement[reference] = _amount(line.get("amount"))

    system = {
        p.provider_reference: p.amount
        for p in Payment.objects.filter(status=Payment.Status.MATCHED, received_at__date=run_date)
    }

    missing_in_system = sorted(ref for ref in statement if ref not in system)
    missing_in_statement = sorted(ref for ref in system if ref not in statement)
    amount_mismatches = [
        {"provider_reference": ref, "system": str(system[ref]), "statement": str(statement[ref])}
        for ref in sorted(set(statement) & set(system))
        if statement[ref] != system[ref]
    ]

    statement_total = sum(statement.values(), Decimal("0.00"))
    system_total = sum(system.values(), Decimal("0.00"))
    run = ReconciliationRun.objects.create(
        run_date=run_date,
        statement_total=statement_total,
        system_total=system_total,
        difference=statement_total - system_total,
        missing_in_system=missing_in_system,
        missing_in_statement=missing_in_statement,
        amount_mismatches=amount_mismatches,
        created_by=user,
    )
    if missing_in_system or missing_in_statement or amount_mismatches:
        notify_group(
            FINANCE_GROUP,
            event_type="reconciliation_difference",
            category=Notification.Category.INVENTORY,
            title="Bank reconciliation has differences",
            message=f"{run_date}: {len(missing_in_system)} not in system, {len(missing_in_statement)} not on statement, {len(amount_mismatches)} amount differences.",
            severity=Notification.Severity.IMPORTANT,
            actor=user,
            object_type="reconciliation",
            object_id=str(run.pk),
            metadata={"date": str(run_date)},
        )
    return run


def confirm_with_dev_code(*, user, reference, code):
    """Development only: a sales rep marks an order paid without the bank."""
    from apps.unitcodes.services import _check_operational_access, _require as require_sales

    require_sales(user, "create_sales_order")
    expected = getattr(settings, "SALES_CONFIRM_DEV_CODE", "")
    if not expected:
        raise ValidationError("Code confirmation is switched off.")
    key = f"confirm-tries:{user.pk}"
    if cache.get(key, 0) >= 5:
        raise ValidationError("Too many wrong codes. Try again in 10 minutes.")
    if not hmac.compare_digest(str(code).encode(), expected.encode()):
        cache.set(key, cache.get(key, 0) + 1, 600)
        raise ValidationError({"confirmation_code": "Wrong code."})

    with transaction.atomic():
        try:
            order = SalesOrder.objects.select_for_update().get(reference=reference)
        except SalesOrder.DoesNotExist:
            raise ValidationError("Order not found.")
        _check_operational_access(user, order.location)
        balance = order.total_amount - order.amount_paid
        if order.status != SalesOrder.Status.PENDING or balance <= 0:
            raise ValidationError("This order is not waiting for payment.")
        Payment.objects.create(
            provider_reference=f"DEV-{uuid.uuid4().hex}", amount=balance,
            status=Payment.Status.MATCHED, order=order, matched_by=user,
        )
        _credit_order(order, balance)
    return order
