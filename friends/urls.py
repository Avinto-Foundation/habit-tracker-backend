from django.urls import path

from .views import (
    FriendListView,
    FriendRequestAcceptView,
    FriendRequestCancelView,
    FriendRequestDeclineView,
    FriendRequestListCreateView,
    InviteAcceptView,
    InviteDeclineView,
    InviteByEmailView,
    InviteDetailView,
    InviteLinkResetView,
    InviteLinkView,
    UnfriendView,
    UserProfileView,
    UserSearchView,
)

# Mounted at /api/ in config/urls.py
urlpatterns = [
    path("users/search/", UserSearchView.as_view(), name="user-search"),
    # After users/search/ ("search" is a reserved username, see accounts.models).
    path("users/<str:username>/", UserProfileView.as_view(), name="user-profile"),
    path("friends/", FriendListView.as_view(), name="friend-list"),
    path("friends/<int:pk>/", UnfriendView.as_view(), name="friend-detail"),
    path("friends/requests/", FriendRequestListCreateView.as_view(), name="friend-requests"),
    path(
        "friends/requests/<int:pk>/", FriendRequestCancelView.as_view(), name="friend-request"
    ),
    path(
        "friends/requests/<int:pk>/accept/",
        FriendRequestAcceptView.as_view(),
        name="friend-request-accept",
    ),
    path(
        "friends/requests/<int:pk>/decline/",
        FriendRequestDeclineView.as_view(),
        name="friend-request-decline",
    ),
    path("invite-link/", InviteLinkView.as_view(), name="invite-link"),
    path("invite-link/reset/", InviteLinkResetView.as_view(), name="invite-link-reset"),
    path("invite-link/email/", InviteByEmailView.as_view(), name="invite-link-email"),
    path("invites/<str:code>/", InviteDetailView.as_view(), name="invite-detail"),
    path("invites/<str:code>/accept/", InviteAcceptView.as_view(), name="invite-accept"),
    path("invites/<str:code>/decline/", InviteDeclineView.as_view(), name="invite-decline"),
]
