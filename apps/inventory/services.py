# apps/inventory/services.py

from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError, transaction
from django.db.models import Sum
from django.utils import timezone

from apps.locations.access import (
    get_active_staff,
    require_location_permission,
)
from apps.locations.models import OrganizationalLocation
from apps.products.models import Product

from .models import (
    InventoryBalance,
    InventoryTransaction,
    InventoryTransactionLine,
    InventoryLedgerEntry,
    InventoryTransfer,
    InventoryTransferDispatch,
    InventoryTransferDispatchLine,
    InventoryTransferReceipt,
    InventoryTransferReceiptLine,
    InventoryTransferException,
    InventoryTransferExceptionAction,
    InventoryTransferExceptionHistory,
)


QUANTITY_PLACES = Decimal("0.001")
COST_PLACES = Decimal("0.0001")
ZERO_QUANTITY = Decimal("0.000")


# ---------------------------------------------------------------------
# Decimal and validation helpers
# ---------------------------------------------------------------------

def _quantity(value):
    try:
        result = Decimal(str(value)).quantize(QUANTITY_PLACES)
    except (InvalidOperation, TypeError, ValueError):
        raise ValidationError("Enter a valid quantity.")

    if not result.is_finite() or result <= 0:
        raise ValidationError("Quantity must be greater than zero.")

    return result


def _nonnegative_quantity(value):
    try:
        result = Decimal(str(value)).quantize(QUANTITY_PLACES)
    except (InvalidOperation, TypeError, ValueError):
        raise ValidationError("Enter a valid quantity.")

    if not result.is_finite() or result < 0:
        raise ValidationError("Quantity cannot be negative.")

    return result


def _cost(value):
    try:
        result = Decimal(str(value)).quantize(
            COST_PLACES,
            rounding=ROUND_HALF_UP,
        )
    except (InvalidOperation, TypeError, ValueError):
        raise ValidationError("Enter a valid unit cost.")

    if not result.is_finite() or result < 0:
        raise ValidationError("Unit cost cannot be negative.")

    return result


def _require_active_staff(user):
    get_active_staff(user)


def _get_active_location(location_id):
    try:
        location = OrganizationalLocation.objects.get(pk=location_id)
    except OrganizationalLocation.DoesNotExist:
        raise ValidationError("The selected location does not exist.")

    if location.status != OrganizationalLocation.Status.ACTIVE:
        raise ValidationError("The selected location is not active.")

    return location


def _get_balance_for_update(location, product):
    """
    Lock an existing balance.

    A missing source balance is treated as zero stock. Dispatch must
    never create stock at a source location.
    """
    try:
        return InventoryBalance.objects.select_for_update().get(
            location=location,
            product=product,
        )
    except InventoryBalance.DoesNotExist:
        raise ValidationError(
            f"No stock balance exists for {product.sku} "
            f"at {location.code}."
        )


def _get_or_create_balance_for_update(location, product):
    """
    Safely obtain a destination balance.

    get_or_create handles the normal case. The nested atomic block
    creates a savepoint so a concurrent unique-key insertion can be
    recovered from without breaking the outer transaction.
    """
    try:
        balance, _ = InventoryBalance.objects.get_or_create(
            location=location,
            product=product,
            defaults={
                "quantity_on_hand": ZERO_QUANTITY,
                "reserved_quantity": ZERO_QUANTITY,
                "average_unit_cost": Decimal("0.0000"),
            },
        )
    except IntegrityError:
        balance = InventoryBalance.objects.get(
            location=location,
            product=product,
        )

    return InventoryBalance.objects.select_for_update().get(
        pk=balance.pk
    )


def _create_ledger_entry(
    *,
    transaction_record,
    transaction_line,
    location,
    product,
    entry_type,
    quantity_change,
    balance_before,
    unit_cost,
    user,
):
    quantity_change = Decimal(quantity_change)
    balance_before = Decimal(balance_before)
    balance_after = balance_before + quantity_change

    if quantity_change == 0:
        raise ValidationError("A ledger movement cannot be zero.")

    if balance_after < 0:
        raise ValidationError(
            "A ledger movement cannot create negative stock."
        )

    return InventoryLedgerEntry.objects.create(
        transaction=transaction_record,
        transaction_line=transaction_line,
        location=location,
        product=product,
        entry_type=entry_type,
        quantity_change=quantity_change,
        balance_before=balance_before,
        balance_after=balance_after,
        unit_cost=_cost(unit_cost),
        performed_by=user,
    )


def _sum_values(queryset, field):
    value = queryset.aggregate(total=Sum(field))["total"]
    return value or ZERO_QUANTITY


# ---------------------------------------------------------------------
# Transfer status
# ---------------------------------------------------------------------

def _refresh_transfer_status(transfer):
    """
    Recalculate status from actual dispatched and confirmed quantities.

    Rejected and damaged quantities count as physically received for
    transfer reconciliation, but they do not enter destination stock.

    An unresolved exception temporarily gives the transfer EXCEPTION
    status. Once all exceptions are resolved, the physical quantities
    determine the normal transfer status again.
    """
    transfer = InventoryTransfer.objects.select_for_update().get(
        pk=transfer.pk
    )

    if transfer.status == InventoryTransfer.Status.CANCELLED:
        return transfer

    planned_lines = list(
        transfer.transaction.lines.select_related("product").all()
    )

    if not planned_lines:
        return transfer

    dispatch_lines = InventoryTransferDispatchLine.objects.filter(
        dispatch__transfer=transfer
    )

    if not dispatch_lines.exists():
        new_status = InventoryTransfer.Status.DRAFT
    else:
        total_planned = sum(
            (line.quantity for line in planned_lines),
            ZERO_QUANTITY,
        )

        total_dispatched = _sum_values(
            dispatch_lines,
            "quantity_dispatched",
        )

        confirmed_receipt_lines = (
            InventoryTransferReceiptLine.objects.filter(
                receipt__dispatch__transfer=transfer,
                receipt__is_confirmed=True,
            )
        )

        total_received = _sum_values(
            confirmed_receipt_lines,
            "quantity_received",
        )

        has_unresolved_exceptions = (
            InventoryTransferException.objects.filter(
                receipt_line__receipt__dispatch__transfer=transfer,
            )
            .exclude(
                status=InventoryTransferException.Status.RESOLVED
            )
            .exists()
        )

        if has_unresolved_exceptions:
            new_status = InventoryTransfer.Status.EXCEPTION

        elif (
            total_dispatched == total_planned
            and total_received == total_dispatched
        ):
            new_status = InventoryTransfer.Status.RECEIVED

        elif total_received > 0:
            new_status = InventoryTransfer.Status.PARTIALLY_RECEIVED

        else:
            new_status = InventoryTransfer.Status.DISPATCHED

    if transfer.status != new_status:
        transfer.status = new_status
        transfer.save(update_fields=["status", "updated_at"])

    return transfer


# ---------------------------------------------------------------------
# Create transfer
# ---------------------------------------------------------------------

@transaction.atomic
def create_transfer(
    *,
    user,
    source_location_id,
    destination_location_id,
    route,
    items,
    notes="",
    external_reference="",
):
    """
    Create a warehouse-to-branch or branch-to-branch transfer.

    items:
        [
            {"product_id": "...", "quantity": "10"},
            {"product_id": "...", "quantity": "5"},
        ]

    This operation checks available stock but does not reserve it.
    Dispatch rechecks availability before reducing source stock.

    No separate manager approval is imposed before dispatch.
    """
    _require_active_staff(user)

    source = _get_active_location(source_location_id)
    destination = _get_active_location(destination_location_id)

    require_location_permission(
        user,
        source,
        "accounts.initiate_stock_transfers",
        allow_global_view=False,
    )

    if source.pk == destination.pk:
        raise ValidationError(
            "Source and destination must be different."
        )

    if route == InventoryTransfer.Route.WAREHOUSE_TO_BRANCH:
        if (
            source.location_type
            != OrganizationalLocation.LocationType.WAREHOUSE
        ):
            raise ValidationError("The source must be a warehouse.")

        if (
            destination.location_type
            != OrganizationalLocation.LocationType.BRANCH
        ):
            raise ValidationError("The destination must be a branch.")

    elif route == InventoryTransfer.Route.BRANCH_TO_BRANCH:
        if (
            source.location_type
            != OrganizationalLocation.LocationType.BRANCH
        ):
            raise ValidationError("The source must be a branch.")

        if (
            destination.location_type
            != OrganizationalLocation.LocationType.BRANCH
        ):
            raise ValidationError("The destination must be a branch.")

    else:
        raise ValidationError("Select a valid transfer route.")

    if not items:
        raise ValidationError(
            "A transfer must contain at least one product."
        )

    transaction_record = InventoryTransaction(
        transaction_type=(
            InventoryTransaction.TransactionType.BRANCH_TRANSFER
        ),
        source_location=source,
        destination_location=destination,
        status=InventoryTransaction.Status.DRAFT,
        external_reference=external_reference,
        notes=notes,
        created_by=user,
    )
    transaction_record.full_clean()
    transaction_record.save()

    transfer = InventoryTransfer(
        transaction=transaction_record,
        route=route,
        status=InventoryTransfer.Status.DRAFT,
    )
    transfer.full_clean()
    transfer.save()

    seen_products = set()

    for item in items:
        try:
            product = Product.objects.get(pk=item["product_id"])
        except (Product.DoesNotExist, KeyError):
            raise ValidationError(
                "One of the selected products does not exist."
            )

        if product.pk in seen_products:
            raise ValidationError(
                f"{product.sku} appears more than once in this transfer."
            )

        seen_products.add(product.pk)
        quantity = _quantity(item.get("quantity"))

        balance = _get_balance_for_update(source, product)

        if balance.available_quantity < quantity:
            raise ValidationError(
                f"Insufficient available stock for {product.sku}. "
                f"Available: {balance.available_quantity}; "
                f"requested: {quantity}."
            )

        InventoryTransactionLine.objects.create(
            transaction=transaction_record,
            product=product,
            quantity=quantity,
            unit_cost=balance.average_unit_cost,
        )

    return transfer


# ---------------------------------------------------------------------
# Dispatch transfer
# ---------------------------------------------------------------------

@transaction.atomic
def dispatch_transfer(
    *,
    user,
    transfer_id,
    items,
    notes="",
):
    """
    Dispatch all or part of a transfer.

    Source stock is reduced at dispatch. The goods remain in transit
    until accepted, rejected or damaged quantities are confirmed at
    the destination.

    items:
        [
            {"transaction_line_id": "...", "quantity": "10"},
        ]
    """
    _require_active_staff(user)

    try:
        transfer = (
            InventoryTransfer.objects.select_for_update(of=("self",))
            .select_related(
                "transaction",
                "transaction__source_location",
                "transaction__destination_location",
            )
            .get(pk=transfer_id)
        )
    except InventoryTransfer.DoesNotExist:
        raise ValidationError("The requested transfer does not exist.")

    if transfer.status in {
        InventoryTransfer.Status.CANCELLED,
        InventoryTransfer.Status.RECEIVED,
    }:
        raise ValidationError("This transfer cannot be dispatched.")

    source = transfer.source_location

    require_location_permission(
        user,
        source,
        "accounts.issue_stock",
        allow_global_view=False,
    )

    if not items:
        raise ValidationError("Provide at least one dispatch line.")

    dispatch = InventoryTransferDispatch.objects.create(
        transfer=transfer,
        dispatched_by=user,
        notes=notes,
    )

    seen_lines = set()

    for item in items:
        try:
            line_id = item["transaction_line_id"]

            transaction_line = (
                InventoryTransactionLine.objects.select_for_update()
                .select_related("product", "transaction")
                .get(
                    pk=line_id,
                    transaction=transfer.transaction,
                )
            )
        except (KeyError, InventoryTransactionLine.DoesNotExist):
            raise ValidationError(
                "A dispatch line does not belong to this transfer."
            )

        if transaction_line.pk in seen_lines:
            raise ValidationError(
                "A transfer line can appear only once per dispatch."
            )

        seen_lines.add(transaction_line.pk)
        quantity = _quantity(item.get("quantity"))

        previous_quantity = _sum_values(
            InventoryTransferDispatchLine.objects.filter(
                transaction_line=transaction_line,
                dispatch__transfer=transfer,
            ),
            "quantity_dispatched",
        )

        remaining_planned = (
            transaction_line.quantity - previous_quantity
        )

        if quantity > remaining_planned:
            raise ValidationError(
                f"Dispatch quantity for {transaction_line.product.sku} "
                f"exceeds the remaining planned quantity "
                f"({remaining_planned})."
            )

        balance = _get_balance_for_update(
            source,
            transaction_line.product,
        )

        if balance.available_quantity < quantity:
            raise ValidationError(
                f"Insufficient available stock for "
                f"{transaction_line.product.sku}. "
                f"Available: {balance.available_quantity}; "
                f"requested: {quantity}."
            )

        # Capture the actual average cost at the time of dispatch.
        dispatch_unit_cost = _cost(balance.average_unit_cost)

        before = balance.quantity_on_hand
        balance.quantity_on_hand -= quantity
        balance.save(
            update_fields=["quantity_on_hand", "updated_at"]
        )

        dispatch_line = InventoryTransferDispatchLine.objects.create(
            dispatch=dispatch,
            transaction_line=transaction_line,
            quantity_dispatched=quantity,
            unit_cost=dispatch_unit_cost,
        )

        _create_ledger_entry(
            transaction_record=transfer.transaction,
            transaction_line=transaction_line,
            location=source,
            product=transaction_line.product,
            entry_type=InventoryLedgerEntry.EntryType.TRANSFER_OUT,
            quantity_change=-quantity,
            balance_before=before,
            unit_cost=dispatch_line.unit_cost,
            user=user,
        )

    # Mark the parent transaction POSTED only when every planned
    # quantity has been dispatched. Partial dispatches remain in DRAFT.
    planned_total = sum(
        transfer.transaction.lines.values_list("quantity", flat=True),
        ZERO_QUANTITY,
    )

    dispatched_total = _sum_values(
        InventoryTransferDispatchLine.objects.filter(
            dispatch__transfer=transfer
        ),
        "quantity_dispatched",
    )

    if (
        dispatched_total == planned_total
        and transfer.transaction.status
        != InventoryTransaction.Status.POSTED
    ):
        transfer.transaction.status = (
            InventoryTransaction.Status.POSTED
        )
        transfer.transaction.posted_by = user
        transfer.transaction.posted_at = timezone.now()
        transfer.transaction.save(
            update_fields=[
                "status",
                "posted_by",
                "posted_at",
                "updated_at",
            ]
        )

    _refresh_transfer_status(transfer)

    return dispatch


# ---------------------------------------------------------------------
# Receive and confirm transfer
# ---------------------------------------------------------------------

@transaction.atomic
def receive_transfer(
    *,
    user,
    dispatch_id,
    items,
    notes="",
):
    """
    Record and confirm a goods-received note.

    The receiving Storekeeper confirms the receipt in this operation.
    Only accepted quantities enter destination inventory.

    items:
        [
            {
                "dispatch_line_id": "...",
                "quantity_received": "10",
                "quantity_accepted": "9",
                "quantity_rejected": "1",
                "quantity_damaged": "0",
                "notes": "",
            },
        ]

    A physical shortage remains outstanding against the dispatch.
    It is not silently treated as accepted stock.
    """
    _require_active_staff(user)

    try:
        dispatch = (
            InventoryTransferDispatch.objects.select_for_update(of=("self",))
            .select_related(
                "transfer",
                "transfer__transaction",
                "transfer__transaction__destination_location",
            )
            .get(pk=dispatch_id)
        )
    except InventoryTransferDispatch.DoesNotExist:
        raise ValidationError("The dispatch does not exist.")

    transfer = InventoryTransfer.objects.select_for_update().get(
        pk=dispatch.transfer_id
    )

    destination = transfer.destination_location

    if transfer.status == InventoryTransfer.Status.CANCELLED:
        raise ValidationError(
            "A cancelled transfer cannot be received."
        )

    require_location_permission(
        user,
        destination,
        "accounts.receive_stock",
        allow_global_view=False,
    )

    if not items:
        raise ValidationError("Provide at least one receipt line.")

    receipt = InventoryTransferReceipt.objects.create(
        dispatch=dispatch,
        received_by=user,
        notes=notes,
    )

    seen_dispatch_lines = set()
    created_exception_lines = []

    for item in items:
        try:
            dispatch_line = (
                InventoryTransferDispatchLine.objects.select_for_update()
                .select_related(
                    "transaction_line",
                    "transaction_line__product",
                    "transaction_line__transaction",
                )
                .get(
                    pk=item["dispatch_line_id"],
                    dispatch=dispatch,
                )
            )
        except (KeyError, InventoryTransferDispatchLine.DoesNotExist):
            raise ValidationError(
                "A receipt line does not belong to this dispatch."
            )

        if dispatch_line.pk in seen_dispatch_lines:
            raise ValidationError(
                "A dispatch line can appear only once per receipt."
            )

        seen_dispatch_lines.add(dispatch_line.pk)

        received = _quantity(item.get("quantity_received"))
        accepted = _nonnegative_quantity(
            item.get("quantity_accepted", 0)
        )
        rejected = _nonnegative_quantity(
            item.get("quantity_rejected", 0)
        )
        damaged = _nonnegative_quantity(
            item.get("quantity_damaged", 0)
        )

        if received != accepted + rejected + damaged:
            raise ValidationError(
                "Received quantity must equal accepted plus rejected "
                "plus damaged quantity."
            )

        previously_received = _sum_values(
            InventoryTransferReceiptLine.objects.filter(
                dispatch_line=dispatch_line,
                receipt__is_confirmed=True,
            ),
            "quantity_received",
        )

        remaining_dispatch = (
            dispatch_line.quantity_dispatched - previously_received
        )

        if received > remaining_dispatch:
            raise ValidationError(
                f"Receipt quantity for "
                f"{dispatch_line.transaction_line.product.sku} "
                f"exceeds the outstanding dispatched quantity "
                f"({remaining_dispatch})."
            )

        receipt_line = InventoryTransferReceiptLine.objects.create(
            receipt=receipt,
            dispatch_line=dispatch_line,
            quantity_received=received,
            quantity_accepted=accepted,
            quantity_rejected=rejected,
            quantity_damaged=damaged,
            notes=item.get("notes", ""),
        )

        if accepted > 0:
            product = dispatch_line.transaction_line.product
            transaction_line = dispatch_line.transaction_line

            balance = _get_or_create_balance_for_update(
                destination,
                product,
            )

            before = balance.quantity_on_hand
            old_value = before * balance.average_unit_cost

            # Use the dispatch-time cost, not the planned cost on the
            # original transaction line.
            accepted_value = accepted * dispatch_line.unit_cost
            new_quantity = before + accepted

            if new_quantity > 0:
                balance.average_unit_cost = (
                    (old_value + accepted_value) / new_quantity
                ).quantize(
                    COST_PLACES,
                    rounding=ROUND_HALF_UP,
                )

            balance.quantity_on_hand = new_quantity
            balance.save(
                update_fields=[
                    "quantity_on_hand",
                    "average_unit_cost",
                    "updated_at",
                ]
            )

            _create_ledger_entry(
                transaction_record=transfer.transaction,
                transaction_line=transaction_line,
                location=destination,
                product=product,
                entry_type=InventoryLedgerEntry.EntryType.TRANSFER_IN,
                quantity_change=accepted,
                balance_before=before,
                unit_cost=dispatch_line.unit_cost,
                user=user,
            )

        if rejected > 0:
            created_exception_lines.append(
                (
                    receipt_line,
                    InventoryTransferException.ExceptionType.REJECTED,
                    rejected,
                )
            )

        if damaged > 0:
            created_exception_lines.append(
                (
                    receipt_line,
                    InventoryTransferException.ExceptionType.DAMAGED,
                    damaged,
                )
            )

    if not seen_dispatch_lines:
        raise ValidationError(
            "A confirmed receipt must contain at least one receipt line."
        )

    # Confirm only after all receipt lines and accepted stock postings
    # have succeeded. The outer transaction makes this atomic.
    receipt.is_confirmed = True
    receipt.confirmed_at = timezone.now()
    receipt.save(
        update_fields=["is_confirmed", "confirmed_at"]
    )

    # Each exception is a separate permanent record. The initial
    # status transition is also written to the append-only history.
    for receipt_line, exception_type, exception_quantity in (
        created_exception_lines
    ):
        exception = InventoryTransferException.objects.create(
            receipt_line=receipt_line,
            exception_type=exception_type,
            quantity_reported=exception_quantity,
            description=receipt_line.notes,
            status=InventoryTransferException.Status.OPEN,
            created_by=user,
        )

        InventoryTransferExceptionHistory.objects.create(
            exception=exception,
            previous_status="",
            new_status=InventoryTransferException.Status.OPEN,
            notes="Exception created when the transfer receipt was confirmed.",
            changed_by=user,
        )

    _refresh_transfer_status(transfer)

    return receipt


# ---------------------------------------------------------------------
# Transfer exception workflow
# ---------------------------------------------------------------------

@transaction.atomic
def change_transfer_exception_status(
    *,
    user,
    exception_id,
    new_status,
    notes="",
):
    """
    Change an exception's workflow status and append a history record.

    Allowed transitions:
        OPEN -> UNDER_REVIEW
        UNDER_REVIEW -> OPEN
        UNDER_REVIEW -> PARTIALLY_RESOLVED
        UNDER_REVIEW -> RESOLVED
        PARTIALLY_RESOLVED -> UNDER_REVIEW
        PARTIALLY_RESOLVED -> RESOLVED

    RESOLVED is terminal. A resolved exception is never reopened;
    a new exception record must be created if a new issue is identified.
    """
    _require_active_staff(user)

    try:
        exception = (
            InventoryTransferException.objects.select_for_update(of=("self",))
            .select_related(
                "receipt_line__receipt__dispatch__transfer",
                "receipt_line__receipt__dispatch__transfer__transaction",
                "receipt_line__receipt__dispatch__transfer__transaction__destination_location",
            )
            .get(pk=exception_id)
        )
    except InventoryTransferException.DoesNotExist:
        raise ValidationError("The transfer exception does not exist.")

    transfer = exception.receipt_line.receipt.dispatch.transfer
    destination = transfer.destination_location

    require_location_permission(
        user,
        destination,
        "accounts.receive_stock",
        allow_global_view=False,
    )

    allowed_transitions = {
        InventoryTransferException.Status.OPEN: {
            InventoryTransferException.Status.UNDER_REVIEW,
        },
        InventoryTransferException.Status.UNDER_REVIEW: {
            InventoryTransferException.Status.OPEN,
            InventoryTransferException.Status.PARTIALLY_RESOLVED,
            InventoryTransferException.Status.RESOLVED,
        },
        InventoryTransferException.Status.PARTIALLY_RESOLVED: {
            InventoryTransferException.Status.UNDER_REVIEW,
            InventoryTransferException.Status.RESOLVED,
        },
        InventoryTransferException.Status.RESOLVED: set(),
    }

    if new_status not in InventoryTransferException.Status.values:
        raise ValidationError("Select a valid exception status.")

    previous_status = exception.status

    if new_status not in allowed_transitions.get(previous_status, set()):
        raise ValidationError(
            f"Exception status cannot change from "
            f"{previous_status} to {new_status}."
        )

    resolved_quantity = exception.quantity_resolved

    if (
        new_status == InventoryTransferException.Status.PARTIALLY_RESOLVED
        and not (
            ZERO_QUANTITY < resolved_quantity
            < exception.quantity_reported
        )
    ):
        raise ValidationError(
            "A partially resolved exception must have some, "
            "but not all, of its quantity formally resolved."
        )

    if (
        new_status == InventoryTransferException.Status.RESOLVED
        and resolved_quantity != exception.quantity_reported
    ):
        raise ValidationError(
            "The exception cannot be resolved until its full "
            "reported quantity has been accounted for."
        )

    exception.status = new_status
    exception.save(update_fields=["status", "updated_at"])

    InventoryTransferExceptionHistory.objects.create(
        exception=exception,
        previous_status=previous_status,
        new_status=new_status,
        notes=notes,
        changed_by=user,
    )

    _refresh_transfer_status(transfer)

    return exception


@transaction.atomic
def record_transfer_exception_action(
    *,
    user,
    exception_id,
    action_type,
    quantity_resolved=0,
    notes="",
    reference="",
):
    """
    Append an investigation or resolution action to an exception.

    quantity_resolved is the quantity formally accounted for by this
    action. It cannot exceed the outstanding exception quantity.

    REPLACEMENT_ARRANGED and INVESTIGATION actions cannot resolve
    quantity. Arranging a replacement does not mean replacement stock
    has been received. Any replacement stock must enter through its
    own authorised receipt workflow.

    This function records exception resolution only. It does not
    create a stock return, write-off or replacement inventory movement.
    """
    _require_active_staff(user)

    try:
        exception = (
            InventoryTransferException.objects.select_for_update(of=("self",))
            .select_related(
                "receipt_line__receipt__dispatch__transfer",
                "receipt_line__receipt__dispatch__transfer__transaction__destination_location",
            )
            .get(pk=exception_id)
        )
    except InventoryTransferException.DoesNotExist:
        raise ValidationError("The transfer exception does not exist.")

    transfer = exception.receipt_line.receipt.dispatch.transfer
    destination = transfer.destination_location

    require_location_permission(
        user,
        destination,
        "accounts.receive_stock",
        allow_global_view=False,
    )

    if exception.status == InventoryTransferException.Status.RESOLVED:
        raise ValidationError(
            "No actions can be added to a resolved exception."
        )

    if action_type not in InventoryTransferExceptionAction.ActionType.values:
        raise ValidationError("Select a valid exception action.")

    quantity = _nonnegative_quantity(quantity_resolved)

    if action_type in {
        InventoryTransferExceptionAction.ActionType.INVESTIGATION,
        InventoryTransferExceptionAction.ActionType.REPLACEMENT_ARRANGED,
    } and quantity > 0:
        raise ValidationError(
            "This action type cannot resolve exception quantity."
        )

    outstanding = exception.quantity_reported - exception.quantity_resolved

    if quantity > outstanding:
        raise ValidationError(
            f"Resolution quantity exceeds the outstanding exception "
            f"quantity ({outstanding})."
        )

    if (
        quantity > 0
        and action_type
        not in {
            InventoryTransferExceptionAction.ActionType.RETURN_TO_SENDER,
            InventoryTransferExceptionAction.ActionType.WRITE_OFF,
            InventoryTransferExceptionAction.ActionType.OTHER,
        }
    ):
        raise ValidationError(
            "Choose a valid disposition action to account for quantity."
        )

    action = InventoryTransferExceptionAction.objects.create(
        exception=exception,
        action_type=action_type,
        quantity_resolved=quantity,
        notes=notes,
        reference=reference,
        performed_by=user,
    )

    total_resolved = exception.quantity_resolved
    previous_status = exception.status

    if total_resolved == exception.quantity_reported:
        new_status = InventoryTransferException.Status.RESOLVED
    elif total_resolved > 0:
        new_status = (
            InventoryTransferException.Status.PARTIALLY_RESOLVED
        )
    elif previous_status == InventoryTransferException.Status.OPEN:
        new_status = InventoryTransferException.Status.UNDER_REVIEW
    else:
        new_status = previous_status

    if new_status != previous_status:
        exception.status = new_status
        exception.save(update_fields=["status", "updated_at"])

        InventoryTransferExceptionHistory.objects.create(
            exception=exception,
            previous_status=previous_status,
            new_status=new_status,
            notes=(
                "Status updated after recording an exception action."
            ),
            changed_by=user,
        )

    _refresh_transfer_status(transfer)

    return action