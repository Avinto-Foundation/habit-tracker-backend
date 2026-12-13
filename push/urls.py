from django.urls import path

from .views import PublicKeyView, SubscriptionView

urlpatterns = [
    path("push/public-key/", PublicKeyView.as_view(), name="push-public-key"),
    path("push/subscriptions/", SubscriptionView.as_view(), name="push-subscriptions"),
]
