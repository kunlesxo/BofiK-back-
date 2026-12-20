from django.urls import include, path
from django.contrib import admin
from django.urls import include, path
from drf_spectacular.views import (
    SpectacularAPIView,
    SpectacularSwaggerView,
)

urlpatterns = [
    path("admin/", admin.site.urls),

    path("api/v1/accounts/", include("apps.accounts.urls")),
    path("api/v1/notifications/", include("apps.notifications.urls")),
    path("api/v1/customers/", include("apps.customers.urls")),
    path("api/v1/locations/", include("apps.locations.urls")),
    path("api/v1/unitcodes/", include("apps.unitcodes.urls")),
    path("api/v1/purchases/", include("apps.purchases.urls")),
    path("api/v1/payments/", include("apps.payments.urls")),
    path("api/v1/products/", include("apps.products.urls")),
    path("api/v1/inventory/", include("apps.inventory.urls")),

    path("api/schema/", SpectacularAPIView.as_view(), name="schema"),
    path(
        "api/docs/",
        SpectacularSwaggerView.as_view(url_name="schema"),
        name="swagger-ui",
    ),
]
