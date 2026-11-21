
from django.db import transaction
from django.utils import timezone

from .models import CustomerChannel, CustomerRestriction


@transaction.atomic
def record_customer_channel(customer, channel):
    record, created = CustomerChannel.objects.get_or_create(
        customer=customer,
        channel=channel,
    )

    if not created:
        CustomerChannel.objects.filter(pk=record.pk).update(
            last_seen_at=timezone.now()
        )
        record.refresh_from_db()

    return record


@transaction.atomic
def restrict_customer(
    customer,
    restriction_type,
    reason,
    staff_user,
):
    if CustomerRestriction.objects.filter(
        customer=customer,
        restriction_type=restriction_type,
        status=CustomerRestriction.Status.ACTIVE,
    ).exists():
        raise ValueError("This restriction is already active.")

    return CustomerRestriction.objects.create(
        customer=customer,
        restriction_type=restriction_type,
        reason=reason,
        created_by=staff_user,
    )


@transaction.atomic
def revoke_customer_restriction(restriction, staff_user):
    if restriction.status != CustomerRestriction.Status.ACTIVE:
        raise ValueError("This restriction is not active.")

    restriction.status = CustomerRestriction.Status.REVOKED
    restriction.revoked_by = staff_user
    restriction.revoked_at = timezone.now()

    restriction.save(
        update_fields=[
            "status",
            "revoked_by",
            "revoked_at",
        ]
    )

    return restriction
