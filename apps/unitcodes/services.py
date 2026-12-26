"""
Unit code rules. Every state change goes through this module so that the
event history, stock counts and permissions stay consistent.
"""

import secrets
import uuid
from decimal import Decimal

from django.core.exceptions import PermissionDenied, ValidationError
from django.db.models import Sum
from django.db import transaction
from django.utils import timezone

from apps.locations.access import (
    get_accessible_locations,
    user_can_access_location,
    user_has_staff_permission,
)
from apps.locations.models import OrganizationalLocation
from apps.notifications.models import Notification
from apps.notifications.services import actor_label, notify_directors, notify_group, notify_location_group

TECHNOLOGY_ROOM_GROUP = "Technology Room"
from apps.products.models import Product, UnitOfMeasure

from .models import (
    SalesCart,
    SalesCartLine,
    SalesOrder,
    SalesOrderLine,
    StockAdjustment,
    UnitCode,
    UnitCodeEvent,
)

Event = UnitCodeEvent.EventType


def _require(user, codename):
    if not user_has_staff_permission(user, f"unitcodes.{codename}"):
        raise PermissionDenied("You do not have permission for this action.")


def _positive_int(value, field):
    try:
        number = int(value)
    except (TypeError, ValueError):
        raise ValidationError({field: "Enter a whole number."})
    if number <= 0:
        raise ValidationError({field: "Must be greater than zero."})
    return number


def _positive_price(value):
    try:
        price = Decimal(str(value))
    except Exception:
        raise ValidationError({"price": "Enter a valid price."})
    if price <= 0:
        raise ValidationError({"price": "Price must be greater than zero."})
    return price.quantize(Decimal("0.01"))


def _new_unit_code():
    """A unit code is an opaque, unguessable identifier. Product, site and purchase live on the record."""
    while True:
        candidate = str(uuid.uuid4()).upper()
        if not UnitCode.objects.filter(code=candidate).exists():
            return candidate


def _new_code_value(prefix):
    """Order references only: a prefix plus a random token."""
    while True:
        candidate = f"{prefix}-{secrets.token_hex(3).upper()}"
        if not SalesOrder.objects.filter(reference=candidate).exists():
            return candidate


def _record(code, event_type, actor, *, quantity_change=0, old="", new="", reference="", reason=""):
    return UnitCodeEvent.objects.create(
        unit_code=code,
        event_type=event_type,
        quantity_change=quantity_change,
        remaining_after=code.quantity_remaining,
        reserved_after=code.quantity_reserved,
        old_value=str(old),
        new_value=str(new),
        reference=reference,
        reason=reason,
        actor=actor,
    )


def _check_operational_access(user, location):
    if not user_can_access_location(user, location, allow_global_view=False):
        raise PermissionDenied("This action is only allowed at a location you are assigned to.")


def _close_if_empty(code, actor):
    if code.quantity_remaining == 0 and code.status != UnitCode.Status.CLOSED:
        code.status = UnitCode.Status.CLOSED
        code.closed_at = timezone.now()
        code.save()
        _record(code, Event.CLOSED, actor, reason="Remaining stock reached zero.")
        notify_group(
            TECHNOLOGY_ROOM_GROUP,
            event_type="unit_code_next_due",
            category=Notification.Category.INVENTORY,
            title="Next unit code due",
            message=(
                f"{code.code} at {code.location.code} has sold out. "
                "Create the next unit code for this product and branch."
            ),
            severity=Notification.Severity.IMPORTANT,
            actor=actor,
            object_type="unit_code",
            object_id=str(code.pk),
            metadata={"location": code.location.code, "product": str(code.product_id)},
        )
        notify_directors(
            event_type="unit_code_closed",
            category=Notification.Category.INVENTORY,
            title="Unit code closed",
            message=f"{code.code} at {code.location.code} has sold out. The next unit code is due.",
            severity=Notification.Severity.INFO,
            actor=actor,
            object_type="unit_code",
            object_id=str(code.pk),
            metadata={"location": code.location.code, "product": str(code.product_id)},
        )


def _issue_code(*, user, purchase, submission, location, quantity, origin, received_on=None,
                counted=None):
    """Create a code from a purchase and its submitted price. Shared by receiving and opening stock."""
    cost_per_unit = purchase.unit_cost
    purchase.quantity_allocated += quantity
    purchase.save()
    code = UnitCode.objects.create(
        code=_new_unit_code(),
        product=purchase.product,
        location=location,
        unit_of_measure=purchase.unit_of_measure,
        origin=origin,
        purchase=purchase,
        price_submission=submission,
        cost_per_unit=cost_per_unit,
        total_cost=(cost_per_unit * quantity).quantize(Decimal("0.01")),
        quantity_received=quantity,
        quantity_remaining=quantity,
        quantity_reserved=0,
        price=submission.selling_price,
        retail_price=submission.retail_price,
        wholesale_price=submission.wholesale_price,
        retail_min_quantity=submission.retail_min_quantity,
        wholesale_min_quantity=submission.wholesale_min_quantity,
        received_on=received_on or timezone.localdate(),
        created_by=user,
    )
    _record(
        code, Event.CREATED, user, quantity_change=quantity,
        new=submission.selling_price, reference=purchase.reference,
        reason=f"Cost {cost_per_unit} per unit from {purchase.reference}",
    )
    if counted is not None:
        code.counted_quantity = counted
        code.receipt_confirmed_at = timezone.now()
        code.receipt_confirmed_by = user
        code.save()
        _record(code, Event.RECEIPT_CONFIRMED, user, quantity_change=0,
                reason=f"Counted {counted} on opening stock")
    return code


def _active_submission(purchase):
    from apps.purchases.models import PriceSubmission
    submission = PriceSubmission.objects.filter(
        purchase=purchase, status=PriceSubmission.Status.APPROVED
    ).first()
    if submission is None:
        raise ValidationError("This purchase has no approved price yet.")
    return submission


TIER_BASE = "BASE"
TIER_RETAIL = "RETAIL"
TIER_WHOLESALE = "WHOLESALE"


def price_for_quantity(code, quantity):
    """The price and tier for buying `quantity` of one unit code in a single sale."""
    if code.wholesale_price is not None and quantity >= code.wholesale_min_quantity:
        return TIER_WHOLESALE, code.wholesale_price
    if code.retail_price is not None and quantity >= code.retail_min_quantity:
        return TIER_RETAIL, code.retail_price
    return TIER_BASE, code.price


def record_price_event(submission, event_type, actor, *, reason=""):
    """Log a price decision on every unit still open from the submission's purchase."""
    codes = UnitCode.objects.filter(purchase=submission.purchase).exclude(status=UnitCode.Status.CLOSED)
    for code in codes:
        _record(code, event_type, actor, new=submission.selling_price,
                reference=submission.purchase.reference, reason=reason)


def reprice_open_units(*, submission, actor):
    """Give every unit still open from this purchase the approved prices, logging each change."""
    codes = (
        UnitCode.objects.select_for_update()
        .filter(purchase=submission.purchase)
        .exclude(status=UnitCode.Status.CLOSED)
    )
    for code in codes:
        before = (code.price, code.retail_price, code.wholesale_price,
                  code.retail_min_quantity, code.wholesale_min_quantity)
        code.price = submission.selling_price
        code.retail_price = submission.retail_price
        code.wholesale_price = submission.wholesale_price
        code.retail_min_quantity = submission.retail_min_quantity
        code.wholesale_min_quantity = submission.wholesale_min_quantity
        code.price_submission = submission
        code.save()
        after = (code.price, code.retail_price, code.wholesale_price,
                 code.retail_min_quantity, code.wholesale_min_quantity)
        if before != after:
            # Orders already placed keep the price they were made at (SalesOrderLine.unit_price).
            _record(code, Event.PRICE_CHANGED, actor, old=before[0], new=code.price,
                    reference=submission.purchase.reference,
                    reason=f"Approved by {actor_label(actor)}; tiers {code.retail_min_quantity}+ / "
                           f"{code.wholesale_min_quantity}+")


def create_unit_code(*, user, purchase_id, price_submission_id, location_id, quantity, received_on=None):
    """Technology room creates a code from a purchase and the active price Finance submitted."""
    from apps.purchases.models import PriceSubmission, Purchase

    _require(user, "create_unit_code")
    quantity = _positive_int(quantity, "quantity")

    with transaction.atomic():
        try:
            purchase = Purchase.objects.select_for_update().get(pk=purchase_id)
        except (Purchase.DoesNotExist, ValueError, ValidationError):
            raise ValidationError({"purchase_id": "Purchase not found."})
        try:
            submission = PriceSubmission.objects.get(
                pk=price_submission_id, purchase=purchase, status=PriceSubmission.Status.APPROVED,
            )
        except (PriceSubmission.DoesNotExist, ValueError, ValidationError):
            raise ValidationError(
                {"price_submission_id": "Use the approved price for this purchase."}
            )
        if quantity > purchase.quantity_unallocated:
            raise ValidationError(
                {"quantity": f"Only {purchase.quantity_unallocated} unallocated from {purchase.reference}."}
            )
        try:
            location = OrganizationalLocation.objects.get(pk=location_id)
        except (OrganizationalLocation.DoesNotExist, ValueError, ValidationError):
            raise ValidationError({"location_id": "Location not found."})
        if location.status != OrganizationalLocation.Status.ACTIVE:
            raise ValidationError({"location_id": "This location is not active."})

        return _issue_code(
            user=user, purchase=purchase, submission=submission, location=location,
            quantity=quantity, origin=UnitCode.Origin.WAREHOUSE_RECEIPT, received_on=received_on,
        )


def set_price(*, user, unit_code_id, price, reason=""):
    """A price change is a new submission for the unit's purchase. The unit keeps its current price until an operations manager approves it."""
    from apps.purchases.services import propose_price_change

    _require(user, "set_unit_price")
    price = _positive_price(price)
    reason = (reason or "").strip()
    if not reason:
        raise ValidationError({"reason": "A reason is required for a price change."})
    with transaction.atomic():
        code = UnitCode.objects.select_for_update().select_related("purchase").get(pk=unit_code_id)
        if code.status == UnitCode.Status.CLOSED:
            raise ValidationError("A closed unit code cannot be repriced.")
        if code.price == price:
            raise ValidationError({"price": "The price is already set to this amount."})
        propose_price_change(
            user=user, purchase=code.purchase, selling_price=price,
            retail_price=code.retail_price, wholesale_price=code.wholesale_price,
            retail_min_quantity=code.retail_min_quantity,
            wholesale_min_quantity=code.wholesale_min_quantity, note=reason,
        )
    return code


def stop_sales(*, user, unit_code_id, reason):
    _require(user, "stop_unit_sales")
    if not reason or not reason.strip():
        raise ValidationError({"reason": "A reason is required to stop sales."})
    with transaction.atomic():
        code = UnitCode.objects.select_for_update().select_related("location").get(pk=unit_code_id)
        if code.status != UnitCode.Status.OPEN:
            raise ValidationError("Only an open unit code can be stopped.")
        code.status = UnitCode.Status.STOPPED
        code.stop_reason = reason.strip()
        code.stopped_by = user
        code.stopped_at = timezone.now()
        code.restart_requested_by = None
        code.restart_requested_at = None
        code.save()
        _record(code, Event.STOPPED, user, reason=reason.strip())
        notify_directors(
            event_type="unit_code_stopped",
            category=Notification.Category.INVENTORY,
            title="Unit code sales stopped",
            message=f"{actor_label(user)} stopped sales on {code.code} at {code.location.code}: {reason.strip()}",
            severity=Notification.Severity.IMPORTANT,
            actor=user,
            object_type="unit_code",
            object_id=str(code.pk),
            metadata={"location": code.location.code},
        )
    return code


def request_restart(*, user, unit_code_id, reason):
    _require(user, "stop_unit_sales")
    if not reason or not reason.strip():
        raise ValidationError({"reason": "A reason is required to request a restart."})
    with transaction.atomic():
        code = UnitCode.objects.select_for_update().get(pk=unit_code_id)
        if code.status != UnitCode.Status.STOPPED:
            raise ValidationError("Only a stopped unit code can be restarted.")
        code.restart_requested_by = user
        code.restart_requested_at = timezone.now()
        code.save()
        _record(code, Event.RESTART_REQUESTED, user, reason=reason.strip())
    return code


def approve_restart(*, user, unit_code_id):
    _require(user, "approve_unit_restart")
    with transaction.atomic():
        code = UnitCode.objects.select_for_update().get(pk=unit_code_id)
        if code.status != UnitCode.Status.STOPPED:
            raise ValidationError("Only a stopped unit code can be restarted.")
        if code.restart_requested_by_id is None:
            raise ValidationError("A restart must be requested before it can be approved.")
        if code.restart_requested_by_id == user.pk:
            raise PermissionDenied("The person who requested the restart cannot approve it.")
        code.status = UnitCode.Status.OPEN
        code.restart_approved_by = user
        code.restart_approved_at = timezone.now()
        code.save()
        _record(code, Event.RESTARTED, user, reason="Restart approved by a second person.")
        notify_directors(
            event_type="unit_code_restarted",
            category=Notification.Category.INVENTORY,
            title="Unit code sales restarted",
            message=f"{actor_label(user)} approved the restart of {code.code} at {code.location.code}.",
            severity=Notification.Severity.INFO,
            actor=user,
            object_type="unit_code",
            object_id=str(code.pk),
            metadata={"location": code.location.code},
        )
    return code


def move_stock(*, user, unit_code_id, quantity, to_location_id, reason=""):
    """Move part of a code to another location. The receiving location gets a new linked code."""
    _require(user, "move_unit_stock")
    quantity = _positive_int(quantity, "quantity")
    try:
        target_location = OrganizationalLocation.objects.get(pk=to_location_id)
    except (OrganizationalLocation.DoesNotExist, ValueError, ValidationError):
        raise ValidationError({"to_location_id": "Destination not found."})
    if target_location.status != OrganizationalLocation.Status.ACTIVE:
        raise ValidationError({"to_location_id": "The destination is not active."})

    with transaction.atomic():
        source = UnitCode.objects.select_for_update().select_related("location").get(pk=unit_code_id)
        _check_operational_access(user, source.location)
        if source.location_id == target_location.pk:
            raise ValidationError({"to_location_id": "Stock must move to a different location."})
        if source.status != UnitCode.Status.OPEN:
            raise ValidationError("Only an open unit code can be moved.")
        if source.receipt_confirmed_at is None:
            raise ValidationError("Count the stock in before moving it on.")
        if quantity > source.available_quantity:
            raise ValidationError({"quantity": f"Only {source.available_quantity} available to move."})

        target = UnitCode.objects.create(
            code=_new_unit_code(),
            product=source.product,
            location=target_location,
            unit_of_measure=source.unit_of_measure,
            origin=UnitCode.Origin.TRANSFER_IN,
            source_code=source,
            quantity_received=quantity,
            quantity_remaining=quantity,
            quantity_reserved=0,
            price=source.price,
            purchase=source.purchase,
            price_submission=source.price_submission,
            cost_per_unit=source.cost_per_unit,
            total_cost=(
                (source.cost_per_unit * quantity).quantize(Decimal("0.01"))
                if source.cost_per_unit is not None else None
            ),
            received_on=timezone.localdate(),
            created_by=user,
        )

        source.quantity_remaining -= quantity
        source.save()
        _record(source, Event.SENT_OUT, user, quantity_change=-quantity,
                reference=target.code, reason=reason)
        _record(target, Event.RECEIVED_IN, user, quantity_change=quantity,
                reference=source.code, reason=reason)
        _record(target, Event.CREATED, user, quantity_change=quantity,
                reference=source.code, new=target.price)
        _close_if_empty(source, user)
    return target


def report_loss(*, user, unit_code_id, quantity, kind, reason):
    """Stock keepers report a shortage or damage on a code at their location."""
    _require(user, "report_unit_shortage")
    quantity = _positive_int(quantity, "quantity")
    if kind not in (Event.SHORTAGE, Event.DAMAGE):
        raise ValidationError({"kind": "Choose shortage or damage."})
    if not reason or not reason.strip():
        raise ValidationError({"reason": "Describe the shortage or damage."})

    with transaction.atomic():
        code = UnitCode.objects.select_for_update().select_related("location").get(pk=unit_code_id)
        _check_operational_access(user, code.location)
        if code.status == UnitCode.Status.CLOSED:
            raise ValidationError("A closed unit code cannot take a shortage.")
        if quantity > code.available_quantity:
            raise ValidationError({"quantity": f"Only {code.available_quantity} available to report against."})
        code.quantity_remaining -= quantity
        code.save()
        _record(code, kind, user, quantity_change=-quantity, reason=reason.strip())
        _close_if_empty(code, user)
    return code


def live_unit_for(location, product):
    """The unit a product sells from at a branch: the oldest open unit that still has stock.

    The next unit of the same product goes on sale only once this one is sold out.
    """
    return (
        UnitCode.objects.filter(
            location=location, product=product,
            status=UnitCode.Status.OPEN, quantity_remaining__gt=0,
        )
        .order_by("created_at")
        .first()
    )


def live_units_at(location_id):
    """One live unit per product at a branch, for the sales terminal's product cards."""
    codes = (
        UnitCode.objects.filter(location_id=location_id, status=UnitCode.Status.OPEN, quantity_remaining__gt=0)
        .order_by("created_at")
    )
    seen = set()
    live = []
    for code in codes:
        if code.product_id not in seen:
            seen.add(code.product_id)
            live.append(code)
    return live


def _require_live_unit(code, location):
    live = live_unit_for(location, code.product)
    if live is None or live.pk != code.pk:
        suffix = f" Sell {live.code} first." if live else ""
        raise ValidationError({"lines": f"{code.code} is not the unit on sale for {code.product.name}.{suffix}"})


def create_sales_order(*, user, location_id, customer_name, lines, customer=None):
    """Rep attaches unit codes to a customer order. Stock is reserved until released."""
    _require(user, "create_sales_order")
    if not customer_name or not str(customer_name).strip():
        raise ValidationError({"customer_name": "Customer name is required."})
    if not lines:
        raise ValidationError({"lines": "Add at least one unit code to the order."})

    try:
        location = OrganizationalLocation.objects.get(pk=location_id)
    except (OrganizationalLocation.DoesNotExist, ValueError, ValidationError):
        raise ValidationError({"location_id": "Location not found."})
    _check_operational_access(user, location)

    requested = []
    seen = set()
    for line in lines:
        code_id = line.get("unit_code_id")
        if code_id in seen:
            raise ValidationError({"lines": "Each unit code can appear once per order."})
        seen.add(code_id)
        requested.append((code_id, _positive_int(line.get("quantity"), "quantity")))

    with transaction.atomic():
        reference = _new_code_value("SO")
        order = SalesOrder.objects.create(
            reference=reference,
            location=location,
            customer_name=str(customer_name).strip(),
            customer=customer,
            total_amount=Decimal("0.00"),
            created_by=user,
        )
        total = Decimal("0.00")
        for code_id, quantity in requested:
            try:
                code = UnitCode.objects.select_for_update().get(pk=code_id)
            except (UnitCode.DoesNotExist, ValueError, ValidationError):
                raise ValidationError({"lines": "A unit code was not found."})
            if code.location_id != location.pk:
                raise ValidationError({"lines": f"{code.code} does not belong to this branch."})
            if code.status != UnitCode.Status.OPEN:
                raise ValidationError({"lines": f"{code.code} is not open for sale."})
            if code.receipt_confirmed_at is None:
                raise ValidationError({"lines": f"{code.code} has not been counted in yet."})
            _require_live_unit(code, location)
            if quantity > code.available_quantity:
                raise ValidationError({"lines": f"{code.code} has only {code.available_quantity} available."})

            tier, unit_price = price_for_quantity(code, quantity)
            line_total = unit_price * quantity
            SalesOrderLine.objects.create(
                order=order,
                unit_code=code,
                quantity=quantity,
                unit_price=unit_price,
                pricing_tier=tier,
                line_total=line_total,
            )
            code.quantity_reserved += quantity
            code.save()
            _record(code, Event.RESERVED, user, reference=reference, quantity_change=0,
                    reason=f"{quantity} reserved for {order.customer_name}")
            total += line_total

        order.total_amount = total
        order.save()
    return order


def _order_lines(order):
    return list(order.lines.select_related("unit_code"))


def release_sales_order(*, user, reference):
    """Stock keeper releases goods against an order reference."""
    _require(user, "release_sales_order")
    with transaction.atomic():
        order = SalesOrder.objects.select_for_update().select_related("location").get(reference=reference)
        _check_operational_access(user, order.location)
        if order.status != SalesOrder.Status.PENDING:
            raise ValidationError("This order has already been released or cancelled.")
        if order.payment_status != SalesOrder.PaymentStatus.PAID:
            raise ValidationError("Goods can only be released once the payment is verified.")

        for line in _order_lines(order):
            code = UnitCode.objects.select_for_update().get(pk=line.unit_code_id)
            code.quantity_reserved -= line.quantity
            code.quantity_remaining -= line.quantity
            code.save()
            _record(code, Event.SALE_RELEASED, user, quantity_change=-line.quantity,
                    reference=order.reference,
                    reason=f"Released to {order.customer_name}")
            _close_if_empty(code, user)

        order.status = SalesOrder.Status.RELEASED
        order.released_by = user
        order.released_at = timezone.now()
        order.save()
        from apps.payments.models import VirtualAccount
        VirtualAccount.objects.filter(order=order).update(status=VirtualAccount.Status.CLOSED)
    return order


def cancel_sales_order(*, user, reference, reason):
    _require(user, "create_sales_order")
    if not reason or not reason.strip():
        raise ValidationError({"reason": "A reason is required to cancel an order."})
    with transaction.atomic():
        order = SalesOrder.objects.select_for_update().select_related("location").get(reference=reference)
        _check_operational_access(user, order.location)
        if order.status != SalesOrder.Status.PENDING:
            raise ValidationError("Only an order awaiting release can be cancelled.")
        if order.amount_paid > 0:
            raise ValidationError("A paid order cannot be cancelled here. Finance must refund it first.")

        for line in _order_lines(order):
            code = UnitCode.objects.select_for_update().get(pk=line.unit_code_id)
            code.quantity_reserved -= line.quantity
            code.save()
            _record(code, Event.RESERVATION_CANCELLED, user, reference=order.reference,
                    reason=reason.strip())

        order.status = SalesOrder.Status.CANCELLED
        order.cancelled_by = user
        order.cancelled_at = timezone.now()
        order.cancel_reason = reason.strip()
        order.save()
        from apps.payments.models import VirtualAccount
        VirtualAccount.objects.filter(order=order).update(status=VirtualAccount.Status.CLOSED)
    return order


def visible_unit_codes(user):
    if user.is_superuser or user_has_staff_permission(user, "unitcodes.view_all_unit_codes"):
        return UnitCode.objects.all()
    _require(user, "view_unit_codes")
    return UnitCode.objects.filter(location__in=get_accessible_locations(user))


def visible_sales_orders(user):
    if user.is_superuser or user_has_staff_permission(user, "unitcodes.view_all_unit_codes"):
        return SalesOrder.objects.all()
    _require(user, "view_unit_codes")
    return SalesOrder.objects.filter(location__in=get_accessible_locations(user))


# ---------- carts (multi-product baskets, one unit code per line) ----------

def _cart_for_operator(user, cart_id, *, lock=False):
    _require(user, "create_sales_order")
    queryset = SalesCart.objects.select_related("location")
    if lock:
        queryset = queryset.select_for_update()
    try:
        cart = queryset.get(pk=cart_id)
    except (SalesCart.DoesNotExist, ValueError, ValidationError):
        raise ValidationError({"cart_id": "Cart not found."})
    _check_operational_access(user, cart.location)
    return cart


def _customer_and_name(customer_id, customer_name):
    """A registered customer buys under their account; a walk-in buys under the name given."""
    from apps.accounts.models import CustomerProfile

    if customer_id:
        try:
            profile = CustomerProfile.objects.select_related("user").get(pk=customer_id)
        except (CustomerProfile.DoesNotExist, ValueError, ValidationError):
            raise ValidationError({"customer_id": "Customer not found."})
        return profile, profile.user.email
    if not customer_name or not str(customer_name).strip():
        raise ValidationError({"customer_name": "Enter the customer's name, or choose a customer account."})
    return None, str(customer_name).strip()


def open_cart(*, user, location_id, customer_name="", customer_id=None, channel="WALK_IN"):
    _require(user, "create_sales_order")
    customer, name = _customer_and_name(customer_id, customer_name)
    try:
        location = OrganizationalLocation.objects.get(pk=location_id)
    except (OrganizationalLocation.DoesNotExist, ValueError, ValidationError):
        raise ValidationError({"location_id": "Location not found."})
    _check_operational_access(user, location)
    return SalesCart.objects.create(
        location=location, customer=customer, customer_name=name, created_by=user,
        channel=channel,
    )


def add_to_cart(*, user, cart_id, product_id, quantity):
    """Add a product to the cart. It sells from the live unit for that product at the branch."""
    from apps.products.models import Product

    quantity = _positive_int(quantity, "quantity")
    with transaction.atomic():
        cart = _cart_for_operator(user, cart_id, lock=True)
        if cart.status != SalesCart.Status.OPEN:
            raise ValidationError("This cart is no longer open.")
        try:
            product = Product.objects.get(pk=product_id)
        except (Product.DoesNotExist, ValueError, ValidationError):
            raise ValidationError({"product_id": "Product not found."})
        code = live_unit_for(cart.location, product)
        if code is None:
            raise ValidationError({"product_id": f"{product.name} is not on sale at this branch right now."})
        if code.receipt_confirmed_at is None:
            raise ValidationError({"product_id": f"{code.code} has not been counted in yet."})
        if quantity > code.available_quantity:
            raise ValidationError({"quantity": f"Only {code.available_quantity} available on {code.code}."})
        SalesCartLine.objects.update_or_create(cart=cart, product=product, defaults={"quantity": quantity})
    return cart


def remove_from_cart(*, user, cart_id, product_id):
    with transaction.atomic():
        cart = _cart_for_operator(user, cart_id, lock=True)
        if cart.status != SalesCart.Status.OPEN:
            raise ValidationError("This cart is no longer open.")
        deleted, _ = cart.lines.filter(product_id=product_id).delete()
        if not deleted:
            raise ValidationError({"product_id": "That product is not in this cart."})
    return cart


def cart_summary(user, cart_id):
    cart = _cart_for_operator(user, cart_id)
    lines = []
    total = Decimal("0.00")
    for line in cart.lines.select_related("product"):
        code = live_unit_for(cart.location, line.product)
        if code is None:
            lines.append({
                "product_id": str(line.product_id), "product": line.product.name,
                "unit_code": None, "unit": None, "quantity": line.quantity, "available": 0,
                "pricing_tier": None, "unit_price": None, "line_total": None,
                "problem": "Not on sale at this branch right now.",
            })
            continue
        tier, unit_price = price_for_quantity(code, line.quantity)
        line_total = unit_price * line.quantity
        total += line_total
        lines.append({
            "product_id": str(line.product_id),
            "product": line.product.name,
            "unit_code": code.code,
            "unit": code.unit_of_measure.code,
            "quantity": line.quantity,
            "available": code.available_quantity,
            "pricing_tier": tier,
            "unit_price": str(unit_price),
            "line_total": str(line_total),
            "problem": None,
        })
    return {
        "id": str(cart.pk),
        "status": cart.status,
        "location": cart.location.code,
        "customer_name": cart.customer_name,
        "channel": cart.channel,
        "customer_id": str(cart.customer_id) if cart.customer_id else None,
        "lines": lines,
        "total_amount": str(total),
    }


def checkout_cart(*, user, cart_id):
    """Turn the cart into one sales order (reserving every line) and issue its bank account."""
    from apps.payments.services import issue_virtual_account

    with transaction.atomic():
        cart = _cart_for_operator(user, cart_id, lock=True)
        if cart.status != SalesCart.Status.OPEN:
            raise ValidationError("This cart has already been checked out.")
        lines = list(cart.lines.select_related("product"))
        if not lines:
            raise ValidationError("Add at least one product to the cart.")
        order_lines = []
        for line in lines:
            code = live_unit_for(cart.location, line.product)
            if code is None:
                raise ValidationError(
                    f"{line.product.name} is no longer on sale at this branch. Remove it from the cart."
                )
            order_lines.append({"unit_code_id": str(code.pk), "quantity": line.quantity})
        order = create_sales_order(
            user=user,
            location_id=cart.location_id,
            customer_name=cart.customer_name,
            customer=cart.customer,
            lines=order_lines,
        )
        order.channel = cart.channel
        order.save(update_fields=["channel"])
        issue_virtual_account(order)
        notify_location_group(
            cart.location,
            "Stock Officer",
            event_type="order_awaiting_payment",
            category=Notification.Category.INVENTORY,
            title="New sales order",
            message=f"{order.reference} for {order.customer_name} ({order.total_amount}). Awaiting payment before release.",
            severity=Notification.Severity.INFO,
            actor=user,
            object_type="sales_order",
            object_id=str(order.pk),
            metadata={"reference": order.reference},
        )
        cart.status = SalesCart.Status.CHECKED_OUT
        cart.order = order
        cart.save()
    return order


# ---------- Stage 5: receiving, adjustments, opening stock ----------

def _non_negative_int(value, field):
    try:
        number = int(value)
    except (TypeError, ValueError):
        raise ValidationError({field: "Enter a whole number."})
    if number < 0:
        raise ValidationError({field: "Cannot be negative."})
    return number


def confirm_receipt(*, user, unit_code_id, counted_quantity, notes=""):
    """A stock officer counts goods that arrived. A short count is recorded as a shortage on receipt."""
    _require(user, "confirm_receipt")
    counted = _non_negative_int(counted_quantity, "counted_quantity")
    with transaction.atomic():
        code = UnitCode.objects.select_for_update().select_related("location").get(pk=unit_code_id)
        _check_operational_access(user, code.location)
        if code.receipt_confirmed_at is not None:
            raise ValidationError("This stock has already been counted in.")
        if code.status == UnitCode.Status.CLOSED:
            raise ValidationError("A closed unit code cannot be counted in.")
        if counted > code.quantity_received:
            raise ValidationError({
                "counted_quantity": f"More than the {code.quantity_received} received. Request a stock adjustment instead.",
            })

        shortage = code.quantity_received - counted
        if shortage:
            code.quantity_remaining -= shortage
            _record(code, Event.SHORTAGE, user, quantity_change=-shortage,
                    reason=f"Shortage on receipt: counted {counted} of {code.quantity_received}")
        code.counted_quantity = counted
        code.receipt_confirmed_at = timezone.now()
        code.receipt_confirmed_by = user
        code.save()
        _record(code, Event.RECEIPT_CONFIRMED, user, reason=notes or f"Counted {counted}")
        _close_if_empty(code, user)
    return code


def request_adjustment(*, user, unit_code_id, quantity_change, reason):
    _require(user, "request_stock_adjustment")
    try:
        change = int(quantity_change)
    except (TypeError, ValueError):
        raise ValidationError({"quantity_change": "Enter a whole number."})
    if change == 0:
        raise ValidationError({"quantity_change": "An adjustment cannot be zero."})
    if not reason or not str(reason).strip():
        raise ValidationError({"reason": "Explain why the stock is being adjusted."})

    with transaction.atomic():
        code = UnitCode.objects.select_for_update().select_related("location").get(pk=unit_code_id)
        _check_operational_access(user, code.location)
        if code.status == UnitCode.Status.CLOSED:
            raise ValidationError("A closed unit code cannot be adjusted.")
        if change < 0 and -change > code.available_quantity:
            raise ValidationError({"quantity_change": f"Only {code.available_quantity} available to take off."})
        return StockAdjustment.objects.create(
            unit_code=code, quantity_change=change, reason=str(reason).strip(), requested_by=user,
        )


def decide_adjustment(*, user, adjustment_id, approve, notes=""):
    _require(user, "approve_stock_adjustment")
    with transaction.atomic():
        adjustment = StockAdjustment.objects.select_for_update().get(pk=adjustment_id)
        if adjustment.status != StockAdjustment.Status.PENDING:
            raise ValidationError("This adjustment has already been decided.")
        if adjustment.requested_by_id == user.pk:
            raise PermissionDenied("The person who requested an adjustment cannot approve it.")

        adjustment.decided_by = user
        adjustment.decided_at = timezone.now()
        adjustment.decision_notes = notes
        if not approve:
            adjustment.status = StockAdjustment.Status.REJECTED
            adjustment.save()
            return adjustment

        code = UnitCode.objects.select_for_update().select_related("location").get(pk=adjustment.unit_code_id)
        change = adjustment.quantity_change
        if change < 0 and -change > code.available_quantity:
            raise ValidationError(f"Only {code.available_quantity} available to take off now.")
        code.quantity_remaining += change
        if change > 0:
            code.quantity_received += change
        code.save()
        _record(code, Event.ADJUSTMENT, user, quantity_change=change,
                reference=f"ADJ-{str(adjustment.pk)[:8]}", reason=adjustment.reason)
        adjustment.status = StockAdjustment.Status.APPROVED
        adjustment.save()
        _close_if_empty(code, user)
    return adjustment


def request_opening_stock(*, user, purchase_id, location_id, quantity, reason):
    """Stock already on a shelf when a site starts using Bofik. Counted now, counts once approved."""
    from apps.purchases.models import Purchase
    from .models import OpeningStockRequest

    _require(user, "request_stock_adjustment")
    quantity = _positive_int(quantity, "quantity")
    if not reason or not str(reason).strip():
        raise ValidationError({"reason": "Describe where the opening count came from."})
    try:
        purchase = Purchase.objects.get(pk=purchase_id)
    except (Purchase.DoesNotExist, ValueError, ValidationError):
        raise ValidationError({"purchase_id": "The purchase this stock came from was not found."})
    try:
        location = OrganizationalLocation.objects.get(pk=location_id)
    except (OrganizationalLocation.DoesNotExist, ValueError, ValidationError):
        raise ValidationError({"location_id": "Location not found."})
    _check_operational_access(user, location)
    if quantity > purchase.quantity_unallocated:
        raise ValidationError({"quantity": f"Only {purchase.quantity_unallocated} unallocated on {purchase.reference}."})
    return OpeningStockRequest.objects.create(
        purchase=purchase, location=location, quantity=quantity,
        reason=str(reason).strip(), requested_by=user,
    )


def decide_opening_stock(*, user, request_id, approve, notes=""):
    from apps.purchases.models import Purchase
    from .models import OpeningStockRequest

    _require(user, "approve_stock_adjustment")
    with transaction.atomic():
        opening = OpeningStockRequest.objects.select_for_update().get(pk=request_id)
        if opening.status != OpeningStockRequest.Status.PENDING:
            raise ValidationError("This opening stock request has already been decided.")
        if opening.requested_by_id == user.pk:
            raise PermissionDenied("The person who requested opening stock cannot approve it.")

        opening.decided_by = user
        opening.decided_at = timezone.now()
        opening.decision_notes = notes
        if not approve:
            opening.status = OpeningStockRequest.Status.REJECTED
            opening.save()
            return opening

        purchase = Purchase.objects.select_for_update().get(pk=opening.purchase_id)
        if opening.quantity > purchase.quantity_unallocated:
            raise ValidationError({"quantity": f"Only {purchase.quantity_unallocated} unallocated on {purchase.reference}."})
        submission = _active_submission(purchase)
        code = _issue_code(
            user=opening.requested_by, purchase=purchase, submission=submission,
            location=opening.location, quantity=opening.quantity,
            origin=UnitCode.Origin.OPENING_STOCK, counted=opening.quantity,
        )
        opening.unit_code = code
        opening.status = OpeningStockRequest.Status.APPROVED
        opening.save()
    return opening


# ---------- Stage 5: site totals and the lists the screens need ----------

def site_summary(user, location_id):
    """Totals for one site. Only people who can see that site get numbers."""
    from .models import OpeningStockRequest
    from apps.payments.models import VirtualAccount  # noqa: F401  (keeps payment status meaningful)

    _require(user, "view_unit_codes")
    try:
        location = OrganizationalLocation.objects.get(pk=location_id)
    except (OrganizationalLocation.DoesNotExist, ValueError, ValidationError):
        raise ValidationError({"location": "Location not found."})
    if not (user.is_superuser or user_has_staff_permission(user, "unitcodes.view_all_unit_codes")):
        if not user_can_access_location(user, location, allow_global_view=False):
            raise PermissionDenied("You can only see totals for a site you are assigned to.")

    codes = UnitCode.objects.filter(location=location)
    open_codes = codes.filter(status=UnitCode.Status.OPEN)
    totals = open_codes.aggregate(
        on_hand=Sum("quantity_remaining"), reserved=Sum("quantity_reserved"),
    )
    orders = SalesOrder.objects.filter(location=location, status=SalesOrder.Status.PENDING)
    return {
        "location": {"id": str(location.pk), "code": location.code, "name": location.name},
        "units_on_hand": totals["on_hand"] or 0,
        "units_reserved": totals["reserved"] or 0,
        "units_available": (totals["on_hand"] or 0) - (totals["reserved"] or 0),
        "codes_open": open_codes.count(),
        "codes_awaiting_count": codes.filter(
            status=UnitCode.Status.OPEN, receipt_confirmed_at__isnull=True
        ).count(),
        "orders_awaiting_payment": orders.exclude(payment_status=SalesOrder.PaymentStatus.PAID).count(),
        "orders_ready_to_release": orders.filter(payment_status=SalesOrder.PaymentStatus.PAID).count(),
        "adjustments_pending": StockAdjustment.objects.filter(
            unit_code__location=location, status=StockAdjustment.Status.PENDING
        ).count(),
        "opening_stock_pending": OpeningStockRequest.objects.filter(
            location=location, status=OpeningStockRequest.Status.PENDING
        ).count(),
    }


def awaiting_count(user):
    _require(user, "confirm_receipt")
    qs = UnitCode.objects.filter(status=UnitCode.Status.OPEN, receipt_confirmed_at__isnull=True)
    if user.is_superuser or user_has_staff_permission(user, "unitcodes.view_all_unit_codes"):
        return qs
    return qs.filter(location__in=get_accessible_locations(user))


def _network_viewer(user):
    """Executives and superusers see every branch; everyone else sees their own."""
    return user.is_superuser or user_has_staff_permission(user, "unitcodes.view_all_unit_codes")


def _bounded_limit(value, default=100, maximum=500):
    if value in (None, ""):
        return default
    try:
        number = int(value)
    except (TypeError, ValueError):
        raise ValidationError({"limit": "limit must be a whole number."})
    return max(1, min(number, maximum))


def _event_row(event):
    code = event.unit_code
    return {
        "id": str(event.pk),
        "created_at": event.created_at.isoformat(),
        "event_type": event.event_type,
        "event_label": event.get_event_type_display(),
        "quantity_change": event.quantity_change,
        "remaining_after": event.remaining_after,
        "reference": event.reference,
        "reason": event.reason,
        "actor": event.actor.email,
        "unit_code": {"id": str(code.pk), "code": code.code, "product": code.product.name},
        "location": {"id": str(code.location_id), "code": code.location.code, "name": code.location.name},
    }


def activity_feed(user, *, location_id=None, since=None, limit=None):
    """Unit code events the user can see, newest first.

    Without `since`, returns the newest `limit` events. With `since`, returns the
    oldest `limit` events after that moment, so a caller that moves its cursor to
    the newest row it received reads a busy stretch in order with no gaps.
    """
    if _network_viewer(user):
        qs = UnitCodeEvent.objects.all()
    else:
        _require(user, "view_unit_codes")
        qs = UnitCodeEvent.objects.filter(unit_code__location__in=get_accessible_locations(user))
    qs = qs.select_related("unit_code", "unit_code__product", "unit_code__location", "actor")
    if location_id:
        qs = qs.filter(unit_code__location_id=location_id)
    bound = _bounded_limit(limit)
    if since:
        batch = list(qs.filter(created_at__gt=since).order_by("created_at", "pk")[:bound])
        batch.reverse()
        return [_event_row(event) for event in batch]
    return [_event_row(event) for event in qs.order_by("-created_at", "-pk")[:bound]]


def daily_sales_report(user, *, day=None, location_id=None):
    """Every unit sold on one day, with totals by branch and by product.

    A sale counts on the day its order was paid, whether or not the goods have
    been released yet. Unpaid and cancelled orders are left out.
    """
    day = day or timezone.localdate()
    if _network_viewer(user):
        lines = SalesOrderLine.objects.all()
    else:
        _require(user, "view_unit_codes")
        lines = SalesOrderLine.objects.filter(order__location__in=get_accessible_locations(user))
    lines = lines.filter(
        order__payment_status=SalesOrder.PaymentStatus.PAID,
        order__paid_at__date=day,
    ).exclude(order__status=SalesOrder.Status.CANCELLED)
    if location_id:
        lines = lines.filter(order__location_id=location_id)

    rows = list(
        lines.select_related(
            "order", "order__location", "order__released_by", "unit_code", "unit_code__product"
        ).order_by("order__paid_at", "pk")
    )

    sales, branches, products, channels = [], {}, {}, {}
    for line in rows:
        order, code = line.order, line.unit_code
        sales.append({
            "sold_at": order.paid_at.isoformat(),
            "status": order.status,
            "released_at": order.released_at.isoformat() if order.released_at else None,
            "reference": order.reference,
            "customer": order.customer_name,
            "location": {"code": order.location.code, "name": order.location.name},
            "unit_code": code.code,
            "unit_code_id": str(code.pk),
            "product": code.product.name,
            "quantity": line.quantity,
            "unit_price": str(line.unit_price),
            "line_total": str(line.line_total),
            "released_by": order.released_by.email if order.released_by_id else None,
        })
        channel = channels.setdefault(order.channel, {
            "channel": order.channel, "units": 0, "value": Decimal("0.00"),
        })
        channel["units"] += line.quantity
        channel["value"] += line.line_total
        branch = branches.setdefault(order.location.code, {
            "code": order.location.code, "name": order.location.name,
            "units": 0, "value": Decimal("0.00"),
        })
        branch["units"] += line.quantity
        branch["value"] += line.line_total
        product = products.setdefault(code.product.name, {
            "product": code.product.name, "units": 0, "value": Decimal("0.00"),
        })
        product["units"] += line.quantity
        product["value"] += line.line_total

    def money(row):
        return {**row, "value": str(row["value"])}

    total_units = sum(b["units"] for b in branches.values())
    total_value = sum((b["value"] for b in branches.values()), Decimal("0.00"))
    return {
        "date": day.isoformat(),
        "totals": {"units": total_units, "value": str(total_value)},
        "by_branch": [money(b) for b in sorted(branches.values(), key=lambda b: b["code"])],
        "by_product": [money(p) for p in sorted(products.values(), key=lambda p: p["product"])],
        "by_channel": [money(c) for c in channels.values()],
        "sales": sales,
    }


def visible_adjustments(user):
    if user.is_superuser or user_has_staff_permission(user, "unitcodes.view_all_unit_codes"):
        return StockAdjustment.objects.select_related("unit_code")
    _require(user, "view_unit_codes")
    return StockAdjustment.objects.select_related("unit_code").filter(
        unit_code__location__in=get_accessible_locations(user)
    )


def visible_opening_requests(user):
    from .models import OpeningStockRequest
    if user.is_superuser or user_has_staff_permission(user, "unitcodes.view_all_unit_codes"):
        return OpeningStockRequest.objects.select_related("purchase", "location")
    _require(user, "view_unit_codes")
    return OpeningStockRequest.objects.select_related("purchase", "location").filter(
        location__in=get_accessible_locations(user)
    )
