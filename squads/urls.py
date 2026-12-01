from django.urls import path

from .views import (
    InviteAcceptView,
    InviteDeclineView,
    MyInvitesView,
    SquadDetailView,
    SquadInviteCancelView,
    SquadInviteCreateView,
    SquadLeaveView,
    SquadListCreateView,
    SquadMemberRemoveView,
)

# Mounted at /api/ in config/urls.py
urlpatterns = [
    path("squads/", SquadListCreateView.as_view(), name="squad-list"),
    path("squads/invites/", MyInvitesView.as_view(), name="my-squad-invites"),
    path(
        "squads/invites/<int:pk>/accept/", InviteAcceptView.as_view(), name="squad-invite-accept"
    ),
    path(
        "squads/invites/<int:pk>/decline/",
        InviteDeclineView.as_view(),
        name="squad-invite-decline",
    ),
    path("squads/<int:pk>/", SquadDetailView.as_view(), name="squad-detail"),
    path("squads/<int:pk>/leave/", SquadLeaveView.as_view(), name="squad-leave"),
    path("squads/<int:pk>/invites/", SquadInviteCreateView.as_view(), name="squad-invites"),
    path(
        "squads/<int:pk>/invites/<int:invite_id>/",
        SquadInviteCancelView.as_view(),
        name="squad-invite",
    ),
    path(
        "squads/<int:pk>/members/<str:username>/",
        SquadMemberRemoveView.as_view(),
        name="squad-member",
    ),
]
