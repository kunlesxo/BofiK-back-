
from django.db.models import Q

from rest_framework import generics
from rest_framework.exceptions import ValidationError
from rest_framework.permissions import IsAuthenticated

from apps.notifications.models import Notification
from apps.notifications.services import (
    actor_label,
    format_naira,
    notify_directors,
)

from .models import Brand, Product, ProductCategory, UnitOfMeasure
from .permissions import (
    BrandPermission,
    ProductCataloguePermission,
    ProductCategoryPermission,
)
from .serializers import (
    BrandSerializer,
    ProductCategorySerializer,
    ProductSerializer,
    UnitOfMeasureSerializer,
)


class ProductCategoryListCreateView(generics.ListCreateAPIView):
    serializer_class = ProductCategorySerializer
    permission_classes = [
        IsAuthenticated,
        ProductCategoryPermission,
    ]

    def get_queryset(self):
        queryset = ProductCategory.objects.select_related("parent")

        active = self.request.query_params.get("active")

        if active == "true":
            queryset = queryset.filter(is_active=True)
        elif active == "false":
            queryset = queryset.filter(is_active=False)

        return queryset


class ProductCategoryDetailView(generics.RetrieveUpdateAPIView):
    serializer_class = ProductCategorySerializer
    permission_classes = [
        IsAuthenticated,
        ProductCategoryPermission,
    ]

    queryset = ProductCategory.objects.select_related("parent")


class UnitOfMeasureListView(generics.ListAPIView):
    serializer_class = UnitOfMeasureSerializer
    permission_classes = [
        IsAuthenticated,
        ProductCataloguePermission,
    ]

    def get_queryset(self):
        return UnitOfMeasure.objects.filter(
            code__in=["CARTON", "BAG", "KEG"],
            is_active=True,
        ).order_by("name")


class ProductListCreateView(generics.ListCreateAPIView):
    serializer_class = ProductSerializer
    permission_classes = [
        IsAuthenticated,
        ProductCataloguePermission,
    ]

    def get_queryset(self):
        queryset = Product.objects.select_related(
            "brand",
            "category",
            "base_unit",
            "created_by",
        )

        search = self.request.query_params.get("search")
        category = self.request.query_params.get("category")
        brand = self.request.query_params.get("brand")
        status = self.request.query_params.get("status")

        if search:
            queryset = queryset.filter(
                Q(name__icontains=search)
                | Q(sku__icontains=search)
                | Q(barcode__icontains=search)
            )

        if category:
            queryset = queryset.filter(category_id=category)

        if brand:
            try:
                brand_id = int(brand)
            except (TypeError, ValueError):
                raise ValidationError({
                    "brand": "A valid brand ID is required."
                })

            queryset = queryset.filter(brand_id=brand_id)

        if status:
            queryset = queryset.filter(status=status.upper())

        return queryset.order_by("name")

    def perform_create(self, serializer):
        product = serializer.save(created_by=self.request.user)

        notify_directors(
            event_type="product.created",
            category=Notification.Category.PRODUCTS,
            title="New product added",
            message=(
                f"{actor_label(self.request.user)} added "
                f"{product.name} ({product.sku}) to the catalogue. "
                f"Wholesale price {format_naira(product.wholesale_price)}, "
                f"retail price {format_naira(product.retail_price)}."
            ),
            actor=self.request.user,
            object_type="product",
            object_id=product.pk,
            metadata={"sku": product.sku, "name": product.name},
        )


class ProductDetailView(generics.RetrieveUpdateAPIView):
    serializer_class = ProductSerializer
    permission_classes = [
        IsAuthenticated,
        ProductCataloguePermission,
    ]

    queryset = Product.objects.select_related(
        "brand",
        "category",
        "base_unit",
        "created_by",
    )

    def perform_update(self, serializer):
        if (
            "base_unit" in serializer.validated_data
            and serializer.validated_data["base_unit"].code
            not in {"CARTON", "BAG", "KEG"}
        ):
            raise ValidationError({
                "base_unit": "Only Carton, Bag and Keg are permitted."
            })

        before = {
            "wholesale_price": serializer.instance.wholesale_price,
            "retail_price": serializer.instance.retail_price,
            "status": serializer.instance.status,
        }

        product = serializer.save()

        actor = self.request.user
        base = {
            "sku": product.sku,
            "name": product.name,
        }

        price_parts = []
        price_meta = {}

        for field, label in (
            ("wholesale_price", "wholesale price"),
            ("retail_price", "retail price"),
        ):
            old = before[field]
            new = getattr(product, field)

            if old != new:
                price_parts.append(
                    f"{label} from {format_naira(old)} "
                    f"to {format_naira(new)}"
                )
                price_meta[field] = {
                    "old": None if old is None else str(old),
                    "new": None if new is None else str(new),
                }

        if price_parts:
            notify_directors(
                event_type="product.price_changed",
                category=Notification.Category.PRODUCTS,
                severity=Notification.Severity.IMPORTANT,
                title=f"Price changed: {product.name}",
                message=(
                    f"{actor_label(actor)} changed the "
                    + " and the ".join(price_parts)
                    + f" of {product.name} ({product.sku})."
                ),
                actor=actor,
                object_type="product",
                object_id=product.pk,
                metadata={**base, **price_meta},
            )

        if before["status"] != product.status:
            notify_directors(
                event_type="product.status_changed",
                category=Notification.Category.PRODUCTS,
                severity=Notification.Severity.IMPORTANT,
                title=f"Product status changed: {product.name}",
                message=(
                    f"{actor_label(actor)} changed the status of "
                    f"{product.name} ({product.sku}) from "
                    f"{before['status']} to {product.status}."
                ),
                actor=actor,
                object_type="product",
                object_id=product.pk,
                metadata={
                    **base,
                    "old_status": before["status"],
                    "new_status": product.status,
                },
            )


class BrandListCreateView(generics.ListCreateAPIView):
    serializer_class = BrandSerializer
    permission_classes = [
        IsAuthenticated,
        BrandPermission,
    ]

    def get_queryset(self):
        queryset = Brand.objects.all()

        active = self.request.query_params.get("active")
        search = self.request.query_params.get("search")

        if active == "true":
            queryset = queryset.filter(is_active=True)
        elif active == "false":
            queryset = queryset.filter(is_active=False)

        if search:
            queryset = queryset.filter(
                Q(name__icontains=search)
                | Q(code__icontains=search)
            )

        return queryset.order_by("name")

    def perform_create(self, serializer):
        brand = serializer.save(created_by=self.request.user)

        notify_directors(
            event_type="brand.created",
            category=Notification.Category.PRODUCTS,
            title="New brand added",
            message=(
                f"{actor_label(self.request.user)} added the brand "
                f"{brand.name}."
            ),
            actor=self.request.user,
            object_type="brand",
            object_id=brand.pk,
            metadata={"name": brand.name, "code": brand.code},
        )


class BrandDetailView(generics.RetrieveUpdateAPIView):
    serializer_class = BrandSerializer
    permission_classes = [
        IsAuthenticated,
        BrandPermission,
    ]

    queryset = Brand.objects.all()

    def perform_update(self, serializer):
        was_active = serializer.instance.is_active

        brand = serializer.save()

        if brand.is_active != was_active:
            state = "reactivated" if brand.is_active else "deactivated"

            notify_directors(
                event_type=f"brand.{state}",
                category=Notification.Category.PRODUCTS,
                severity=Notification.Severity.IMPORTANT,
                title=f"Brand {state}: {brand.name}",
                message=(
                    f"{actor_label(self.request.user)} {state} the "
                    f"brand {brand.name}."
                ),
                actor=self.request.user,
                object_type="brand",
                object_id=brand.pk,
                metadata={"name": brand.name, "code": brand.code},
            )
