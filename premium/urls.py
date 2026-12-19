from django.urls import path

from .views import BuyView, PremiumView, VerifyView

# Mounted at /api/ in config/urls.py
urlpatterns = [
    path("premium/", PremiumView.as_view(), name="premium"),
    path("premium/buy/", BuyView.as_view(), name="premium-buy"),
    path("premium/esewa/verify/", VerifyView.as_view(), name="premium-esewa-verify"),
]
