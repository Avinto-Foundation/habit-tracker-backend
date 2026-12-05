from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import (
    OpenApiExample,
    OpenApiResponse,
    extend_schema,
    extend_schema_view,
)
from rest_framework import generics, status
from rest_framework.parsers import FormParser, MultiPartParser
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework_simplejwt.exceptions import InvalidToken, TokenError
from rest_framework_simplejwt.token_blacklist.models import BlacklistedToken, OutstandingToken

from .serializers import (
    AvatarUploadSerializer,
    ChangePasswordSerializer,
    GoogleLoginSerializer,
    LoginSerializer,
    LogoutSerializer,
    MeSerializer,
    PasswordResetConfirmSerializer,
    PasswordResetRequestSerializer,
    RefreshSerializer,
    RegisterSerializer,
)
from .tokens import refresh_token_for

USER_EXAMPLE = {
    "id": 1,
    "full_name": "Samikshya Adhikari",
    "username": "samikshya",
    "email": "sam@example.com",
    "timezone": "Asia/Kathmandu",
    "bio": "Reading 20 pages a day.",
    "avatar": "http://localhost:8000/media/avatars/1/3f2b9c.webp",
    "date_joined": "2026-11-18T08:00:00Z",
}
TOKEN_EXAMPLE = "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9..."


def error_response(description: str, example: dict) -> OpenApiResponse:
    """Swagger docs for an error response with one example body."""
    return OpenApiResponse(
        response=OpenApiTypes.OBJECT,
        description=description,
        examples=[OpenApiExample(description, value=example)],
    )


class PublicTokenView(generics.GenericAPIView):
    """Base for the token endpoints: open to everyone, and bad tokens or
    credentials give a proper 401 (not 403 or a server error)."""

    permission_classes = [AllowAny]
    authentication_classes = []  # These endpoints are how you *get* logged in.

    def get_authenticate_header(self, request) -> str:
        # Without this, DRF turns 401 into 403 when a view has no authentication class.
        return 'Bearer realm="api"'

    def handle_exception(self, exc):
        if isinstance(exc, TokenError):  # expired, tampered with or blacklisted token
            exc = InvalidToken(exc.args[0])
        return super().handle_exception(exc)


# --- Sign up -----------------------------------------------------------------


@extend_schema_view(
    post=extend_schema(
        summary="Create an account",
        description=(
            "Sign up with full name, username, email and password. No login needed.\n\n"
            "Email and username are unique (upper/lower case is ignored). The password must "
            "follow Django's rules: at least 8 characters, not too common, not only numbers "
            "and not too similar to your name, username or email. `timezone` is optional "
            "and defaults to `UTC`.\n\n"
            "`invite_code` is optional: the code from a friend's invite link. The new user "
            "then gets a **friend request** from that friend (to accept or decline). A wrong "
            "or old code is ignored, so it never blocks sign-up."
        ),
        tags=["auth"],
        examples=[
            OpenApiExample(
                "Sign up",
                request_only=True,
                value={
                    "full_name": "Samikshya Adhikari",
                    "username": "samikshya",
                    "email": "sam@example.com",
                    "password": "my-Strong-pass-1",
                    "password_confirm": "my-Strong-pass-1",
                    "timezone": "Asia/Kathmandu",
                },
            ),
            OpenApiExample(
                "Account created", response_only=True, status_codes=["201"], value=USER_EXAMPLE
            ),
        ],
        responses={
            201: RegisterSerializer,
            400: error_response(
                "Invalid data. Each field with a problem has a list of messages.",
                {
                    "email": ["An account with this email already exists."],
                    "password_confirm": ["Passwords don't match."],
                },
            ),
        },
    )
)
class RegisterView(generics.CreateAPIView):
    """POST /api/auth/register/: create a new account."""

    serializer_class = RegisterSerializer
    permission_classes = [AllowAny]
    authentication_classes = []  # Signing up never needs an existing login.


# --- Log in ------------------------------------------------------------------


class LoginView(PublicTokenView):
    """POST /api/auth/login/: swap email + password for JWT tokens."""

    serializer_class = LoginSerializer

    @extend_schema(
        summary="Log in",
        description=(
            "Log in with email and password. Returns an **access** token (15 minutes) and a "
            "**refresh** token (1 day, or 7 days with `remember_me`), plus the user's details.\n\n"
            "Send the access token on later requests as `Authorization: Bearer <access>`. "
            "In Swagger, click **Authorize** and paste the access token."
        ),
        tags=["auth"],
        examples=[
            OpenApiExample(
                "Log in",
                request_only=True,
                value={"email": "sam@example.com", "password": "my-Strong-pass-1", "remember_me": True},
            ),
            OpenApiExample(
                "Logged in",
                response_only=True,
                status_codes=["200"],
                value={"access": TOKEN_EXAMPLE, "refresh": TOKEN_EXAMPLE, "user": USER_EXAMPLE},
            ),
        ],
        responses={
            200: LoginSerializer,
            400: error_response("A field is missing or invalid.", {"email": ["This field is required."]}),
            401: error_response(
                "Wrong email or password.", {"detail": "Email or password is incorrect."}
            ),
        },
    )
    def post(self, request):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        return Response(serializer.validated_data, status=status.HTTP_200_OK)


# --- Refresh -----------------------------------------------------------------


class RefreshView(PublicTokenView):
    """POST /api/auth/token/refresh/: get a new access token."""

    serializer_class = RefreshSerializer

    @extend_schema(
        summary="Get a new access token",
        description=(
            "Send your refresh token to get a new access token **and** a new refresh token. "
            "The old refresh token stops working, so always keep the newest one."
        ),
        tags=["auth"],
        examples=[
            OpenApiExample("Refresh", request_only=True, value={"refresh": TOKEN_EXAMPLE}),
            OpenApiExample(
                "New tokens",
                response_only=True,
                status_codes=["200"],
                value={"access": TOKEN_EXAMPLE, "refresh": TOKEN_EXAMPLE},
            ),
        ],
        responses={
            200: RefreshSerializer,
            401: error_response(
                "The refresh token is expired, invalid or already used.",
                {"detail": "Token is blacklisted", "code": "token_not_valid"},
            ),
        },
    )
    def post(self, request):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        return Response(serializer.validated_data, status=status.HTTP_200_OK)


# --- Log out -----------------------------------------------------------------


class LogoutView(PublicTokenView):
    """POST /api/auth/logout/: make a refresh token unusable."""

    serializer_class = LogoutSerializer

    @extend_schema(
        summary="Log out",
        description=(
            "Blacklists the refresh token so it can't be used again. The frontend should also "
            "delete both tokens. (An access token keeps working until it expires, at most "
            "15 minutes.)"
        ),
        tags=["auth"],
        examples=[OpenApiExample("Log out", request_only=True, value={"refresh": TOKEN_EXAMPLE})],
        responses={
            205: OpenApiResponse(description="Logged out. No response body."),
            401: error_response(
                "The refresh token is expired, invalid or already used.",
                {"detail": "Token is blacklisted", "code": "token_not_valid"},
            ),
        },
    )
    def post(self, request):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        return Response(status=status.HTTP_205_RESET_CONTENT)


# --- Google sign-in ----------------------------------------------------------


class GoogleLoginView(PublicTokenView):
    """POST /api/auth/google/: sign up or log in with a Google account."""

    serializer_class = GoogleLoginSerializer

    @extend_schema(
        summary="Continue with Google",
        description=(
            "Send the ID token (the `credential`) the frontend got from Google's sign-in "
            "button. The backend checks it with Google, then:\n\n"
            "- **email already has an account** → logs in to that account (**200**)\n"
            "- **new email** → creates an account (**201**) with the name from Google and a "
            "username made from the email (e.g. `john_doe`). It has no password.\n\n"
            "Returns the same tokens as normal login, plus `created`.\n\n"
            "`invite_code` (optional) works like in sign-up, but only when a new account is "
            "created."
        ),
        tags=["auth"],
        examples=[
            OpenApiExample(
                "Google sign-in",
                request_only=True,
                value={"id_token": TOKEN_EXAMPLE, "remember_me": True, "timezone": "Asia/Kathmandu"},
            ),
            OpenApiExample(
                "New account",
                response_only=True,
                status_codes=["201"],
                value={
                    "access": TOKEN_EXAMPLE,
                    "refresh": TOKEN_EXAMPLE,
                    "user": USER_EXAMPLE,
                    "created": True,
                },
            ),
        ],
        responses={
            200: GoogleLoginSerializer,
            201: GoogleLoginSerializer,
            400: error_response("`id_token` is missing.", {"id_token": ["This field is required."]}),
            401: error_response(
                "The Google token is fake, expired, for another app, or the email isn't verified.",
                {"detail": "Google sign-in failed. Please try again."},
            ),
            503: error_response(
                "Google sign-in isn't set up on the server, or Google can't be reached.",
                {"detail": "Google sign-in is not available right now. Please use email and password."},
            ),
        },
    )
    def post(self, request):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        return Response(data, status=status.HTTP_201_CREATED if data["created"] else status.HTTP_200_OK)


# --- Current user ------------------------------------------------------------

NOT_LOGGED_IN = error_response(
    "No valid access token was sent.",
    {"detail": "Authentication credentials were not provided."},
)


@extend_schema_view(
    get=extend_schema(
        summary="Get the logged-in user",
        description=(
            "Returns your own details. Needs `Authorization: Bearer <access token>` "
            "(in Swagger: log in, then click **Authorize** and paste the access token)."
        ),
        tags=["auth"],
        responses={200: MeSerializer, 401: NOT_LOGGED_IN},
    ),
    patch=extend_schema(
        summary="Update the logged-in user",
        description=(
            "Change your `full_name`, `username`, `timezone` and/or `bio` (max 160 characters). "
            "Send only the fields you want to change. Same rules as sign-up. `email`, `id` "
            "and `date_joined` can't be changed. The photo has its own endpoint "
            "(`/api/auth/me/avatar/`) and so does the password (`/api/auth/me/password/`)."
        ),
        tags=["auth"],
        examples=[
            OpenApiExample(
                "Set time zone",
                request_only=True,
                value={"timezone": "Asia/Kathmandu"},
            ),
            OpenApiExample(
                "Updated",
                response_only=True,
                status_codes=["200"],
                value=USER_EXAMPLE,
            ),
        ],
        responses={
            200: MeSerializer,
            400: error_response(
                "Invalid data. Each field with a problem has a list of messages.",
                {"username": ["This username is already taken."]},
            ),
            401: NOT_LOGGED_IN,
        },
    ),
)
class MeView(generics.RetrieveUpdateAPIView):
    """GET / PATCH /api/auth/me/: the logged-in user's own details.

    Uses the project default permission (IsAuthenticated), so a valid access token
    is required.
    """

    serializer_class = MeSerializer
    http_method_names = ["get", "patch", "head", "options"]  # no PUT: always partial updates

    def get_object(self):
        return self.request.user


class MeAvatarView(generics.GenericAPIView):
    """PUT / DELETE /api/auth/me/avatar/: set or remove your profile photo."""

    serializer_class = AvatarUploadSerializer
    parser_classes = [MultiPartParser, FormParser]

    def profile(self, user) -> Response:
        return Response(MeSerializer(user, context=self.get_serializer_context()).data)

    @extend_schema(
        summary="Upload a profile photo",
        description=(
            "Send the photo as `multipart/form-data` in a field called `avatar`. JPG, PNG or "
            "WebP, at most 2 MB. It is checked to be a real image, shrunk to 512 x 512 px and "
            "saved as WebP **without its hidden data** (e.g. the GPS location phones add). "
            "Replaces your old photo. Returns your updated profile."
        ),
        tags=["auth"],
        request={"multipart/form-data": AvatarUploadSerializer},
        responses={
            200: MeSerializer,
            400: error_response(
                "Not a usable photo.", {"avatar": ["The photo is too big. Choose one under 2 MB."]}
            ),
            401: NOT_LOGGED_IN,
        },
    )
    def put(self, request):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user = request.user
        old_photo = user.avatar.name
        user.avatar.save("avatar.webp", serializer.validated_data["avatar"], save=True)
        if old_photo:
            user.avatar.storage.delete(old_photo)  # don't leave the old file behind
        return self.profile(user)

    @extend_schema(
        summary="Remove your profile photo",
        description="Deletes the photo file. The app shows your initials instead.",
        tags=["auth"],
        request=None,
        responses={200: MeSerializer, 401: NOT_LOGGED_IN},
    )
    def delete(self, request):
        user = request.user
        if user.avatar:
            user.avatar.delete(save=True)
        return self.profile(user)


class ChangePasswordView(generics.GenericAPIView):
    """POST /api/auth/me/password/: change your password while logged in."""

    serializer_class = ChangePasswordSerializer
    # At most 10 tries per hour, so a stolen login can't guess the current password.
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "password_change"

    @extend_schema(
        summary="Change your password",
        description=(
            "Needs your `current_password`, plus the new password twice (same rules as "
            "sign-up). For safety, **every other login is ended**: their refresh tokens are "
            "blocked, so other devices are logged out within 15 minutes. This device gets "
            "new `access` and `refresh` tokens to keep using. Limited to 10 tries per hour."
        ),
        tags=["auth"],
        examples=[
            OpenApiExample(
                "Change password",
                request_only=True,
                value={
                    "current_password": "old-Strong-pass-1",
                    "new_password": "new-Strong-pass-2",
                    "new_password_confirm": "new-Strong-pass-2",
                    "remember_me": False,
                },
            ),
            OpenApiExample(
                "Changed",
                response_only=True,
                status_codes=["200"],
                value={"access": TOKEN_EXAMPLE, "refresh": TOKEN_EXAMPLE},
            ),
        ],
        responses={
            200: ChangePasswordSerializer,
            400: error_response(
                "Wrong current password or the new one isn't allowed.",
                {"current_password": ["Your current password is incorrect."]},
            ),
            401: NOT_LOGGED_IN,
        },
    )
    def post(self, request):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user = request.user
        user.set_password(serializer.validated_data["new_password"])
        user.save(update_fields=["password"])

        # Log out everywhere: block every refresh token this user still has...
        for token in OutstandingToken.objects.filter(user=user):
            BlacklistedToken.objects.get_or_create(token=token)
        # ...then give this device a fresh pair.
        refresh = refresh_token_for(user, remember_me=serializer.validated_data["remember_me"])
        return Response({"access": str(refresh.access_token), "refresh": str(refresh)})


# --- Password reset ------------------------------------------------------------

RESET_REQUESTED = (
    "If an account with that email exists, we've sent a link to reset the password. "
    "Check your inbox (and spam folder)."
)
PASSWORD_CHANGED = "Your password has been changed. Please log in with your new password."


class PasswordResetRequestView(generics.GenericAPIView):
    """POST /api/auth/password-reset/: email a one-time reset link."""

    serializer_class = PasswordResetRequestSerializer
    permission_classes = [AllowAny]
    authentication_classes = []
    # At most 5 requests per hour from one address, so nobody can flood inboxes.
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "password_reset"

    @extend_schema(
        summary="Ask for a password reset link",
        description=(
            "Emails a link to `<FRONTEND_URL>/reset-password?uid=…&token=…`. The link works "
            "once and expires after 1 hour.\n\n"
            "The answer is **always the same**, whether or not the email has an account, so "
            "this can't be used to find out who is registered. Limited to 5 requests per hour."
        ),
        tags=["auth"],
        examples=[
            OpenApiExample("Request", request_only=True, value={"email": "sam@example.com"}),
            OpenApiExample(
                "Sent", response_only=True, status_codes=["200"], value={"detail": RESET_REQUESTED}
            ),
        ],
        responses={
            200: OpenApiResponse(response=OpenApiTypes.OBJECT, description="Always this answer."),
            400: error_response("The email is missing or invalid.", {"email": ["Enter a valid email address."]}),
            429: error_response(
                "Too many requests.",
                {"detail": "Request was throttled. Expected available in 3600 seconds."},
            ),
        },
    )
    def post(self, request):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response({"detail": RESET_REQUESTED}, status=status.HTTP_200_OK)


class PasswordResetConfirmView(generics.GenericAPIView):
    """POST /api/auth/password-reset/confirm/: choose a new password with the link."""

    serializer_class = PasswordResetConfirmSerializer
    permission_classes = [AllowAny]
    authentication_classes = []

    @extend_schema(
        summary="Set a new password",
        description=(
            "Send the `uid` and `token` from the reset link with the new password (same rules "
            "as sign-up). On success the user is **logged out on every device** and must log "
            "in with the new password."
        ),
        tags=["auth"],
        examples=[
            OpenApiExample(
                "New password",
                request_only=True,
                value={
                    "uid": "MQ",
                    "token": "cd1x5b-0c8f2e6f1b2a3c4d5e6f7a8b9c0d1e2f",
                    "new_password": "my-New-pass-2",
                    "new_password_confirm": "my-New-pass-2",
                },
            ),
            OpenApiExample(
                "Changed", response_only=True, status_codes=["200"], value={"detail": PASSWORD_CHANGED}
            ),
        ],
        responses={
            200: OpenApiResponse(response=OpenApiTypes.OBJECT, description="Password changed."),
            400: error_response(
                "Invalid/expired link, or the new password breaks a rule.",
                {"token": [PasswordResetConfirmSerializer.INVALID_LINK]},
            ),
        },
    )
    def post(self, request):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response({"detail": PASSWORD_CHANGED}, status=status.HTTP_200_OK)
