
from django.db.models import Q

from rest_framework import generics
from rest_framework.exceptions import ValidationError
from rest_framework.permissions import IsAuthenticated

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
            code__in=["CARTON", "BAG"],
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
        serializer.save(created_by=self.request.user)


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
            not in {"CARTON", "BAG"}
        ):
            raise ValidationError({
                "base_unit": "Only Carton and Bag are permitted."
            })

        serializer.save()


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
        serializer.save(created_by=self.request.user)


class BrandDetailView(generics.RetrieveUpdateAPIView):
    serializer_class = BrandSerializer
    permission_classes = [
        IsAuthenticated,
        BrandPermission,
    ]

    queryset = Brand.objects.all()
