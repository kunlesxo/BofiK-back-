from django.urls import path

from .views import BankWebhookView, ManualMatchView, ReconciliationView, UnmatchedPaymentsView

urlpatterns = [
    path("webhooks/bank/", BankWebhookView.as_view(), name="bank-webhook"),
    path("unmatched/", UnmatchedPaymentsView.as_view(), name="payments-unmatched"),
    path("<uuid:pk>/match/", ManualMatchView.as_view(), name="payment-match"),
    path("reconciliations/", ReconciliationView.as_view(), name="reconciliations"),
]
