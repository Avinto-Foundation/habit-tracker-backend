from django.urls import path

from .views import test_esewa, test_esewa_cancel, test_esewa_pay

# Mounted at /api/ in config/urls.py. Only answer in local mode (ESEWA_MODE=local).
urlpatterns = [
    path("payments/test-esewa/", test_esewa, name="test-esewa"),
    path("payments/test-esewa/pay/", test_esewa_pay, name="test-esewa-pay"),
    path("payments/test-esewa/cancel/", test_esewa_cancel, name="test-esewa-cancel"),
]
