
from django.urls import path

from .views import (
    BrandDetailView,
    BrandListCreateView,
    ProductCategoryDetailView,
    ProductCategoryListCreateView,
    ProductDetailView,
    ProductListCreateView,
    UnitOfMeasureListView,
)

urlpatterns = [
    path("brands/", BrandListCreateView.as_view(), name="brand-list"),
    path("brands/<int:pk>/", BrandDetailView.as_view(), name="brand-detail"),

    path(
        "categories/",
        ProductCategoryListCreateView.as_view(),
        name="product-category-list",
    ),
    path(
        "categories/<int:pk>/",
        ProductCategoryDetailView.as_view(),
        name="product-category-detail",
    ),
    path("units/", UnitOfMeasureListView.as_view(), name="unit-list"),
    path("", ProductListCreateView.as_view(), name="product-list"),
    path("<uuid:pk>/", ProductDetailView.as_view(), name="product-detail"),
]