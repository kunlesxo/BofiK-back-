
from apps.accounts.models import CustomerProfile


def filter_customers(queryset, params):
    search = params.get("search")
    city = params.get("city")
    state = params.get("state")
    channel = params.get("channel")

    if search:
        queryset = queryset.filter(
            user__email__icontains=search
        ) | queryset.filter(
            user__phone_number__icontains=search
        ) | queryset.filter(
            user__first_name__icontains=search
        ) | queryset.filter(
            user__last_name__icontains=search
        )

    if city:
        queryset = queryset.filter(city__icontains=city)

    if state:
        queryset = queryset.filter(state__icontains=state)

    if channel:
        queryset = queryset.filter(channels__channel=channel)

    return queryset.distinct()
