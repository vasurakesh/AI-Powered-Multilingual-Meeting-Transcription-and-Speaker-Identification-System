from django.contrib.auth import get_user_model
from rest_framework import generics, mixins, permissions, status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import AuthenticationFailed, ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework_simplejwt.exceptions import TokenError
from rest_framework_simplejwt.tokens import RefreshToken
from rest_framework_simplejwt.views import TokenObtainPairView, TokenRefreshView

from apps.core import audit

from .permissions import IsAdminRole
from .serializers import (
    ChangePasswordSerializer,
    LoginSerializer,
    LogoutSerializer,
    ProfileSerializer,
    SetPasswordSerializer,
    UserCreateSerializer,
    UserSerializer,
)

User = get_user_model()


class LoginView(TokenObtainPairView):
    serializer_class = LoginSerializer
    throttle_scope = "login"

    def post(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        try:
            serializer.is_valid(raise_exception=True)
        except AuthenticationFailed:
            audit.record(
                request, "auth.login_failed", metadata={"username": str(request.data.get("username", ""))[:150]}
            )
            raise
        audit.record(request, "auth.login", user=serializer.user)
        return Response(serializer.validated_data, status=status.HTTP_200_OK)


class RefreshView(TokenRefreshView):
    pass


class LogoutView(APIView):
    """Blacklists the refresh token so it cannot be used again."""

    def post(self, request):
        serializer = LogoutSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            token = RefreshToken(serializer.validated_data["refresh"])
            if str(token.get("user_id")) != str(request.user.pk):
                raise ValidationError({"refresh": "Token does not belong to this user."})
            token.blacklist()
        except TokenError as exc:
            raise ValidationError({"refresh": str(exc)}) from exc
        audit.record(request, "auth.logout")
        return Response(status=status.HTTP_205_RESET_CONTENT)


class MeView(generics.RetrieveUpdateAPIView):
    serializer_class = ProfileSerializer

    def get_object(self):
        return self.request.user


class ChangePasswordView(APIView):
    def post(self, request):
        serializer = ChangePasswordSerializer(data=request.data, context={"user": request.user})
        serializer.is_valid(raise_exception=True)
        request.user.set_password(serializer.validated_data["new_password"])
        request.user.save(update_fields=["password"])
        audit.record(request, "auth.password_changed", target=request.user)
        return Response(status=status.HTTP_204_NO_CONTENT)


class UserViewSet(
    mixins.ListModelMixin,
    mixins.RetrieveModelMixin,
    mixins.CreateModelMixin,
    mixins.UpdateModelMixin,
    mixins.DestroyModelMixin,
    viewsets.GenericViewSet,
):
    """
    Administrator-only user management. "Deleting" a user deactivates the
    account so that meetings and audit history keep their owner.
    """

    queryset = User.objects.all().order_by("username")
    permission_classes = [permissions.IsAuthenticated, IsAdminRole]

    def get_serializer_class(self):
        return UserCreateSerializer if self.action == "create" else UserSerializer

    def get_queryset(self):
        qs = super().get_queryset()
        search = self.request.query_params.get("search")
        if search:
            qs = qs.filter(username__icontains=search) | qs.filter(email__icontains=search)
        return qs

    def perform_create(self, serializer):
        user = serializer.save()
        audit.record(self.request, "user.created", target=user, metadata={"role": user.role})

    def perform_update(self, serializer):
        instance = serializer.instance
        if instance == self.request.user:
            if serializer.validated_data.get("is_active") is False:
                raise ValidationError({"is_active": "You cannot deactivate your own account."})
            if serializer.validated_data.get("role", instance.role) != instance.role:
                raise ValidationError({"role": "You cannot change your own role."})
        user = serializer.save()
        audit.record(self.request, "user.updated", target=user, metadata={"fields": sorted(serializer.validated_data)})

    def perform_destroy(self, instance):
        if instance == self.request.user:
            raise ValidationError({"detail": "You cannot deactivate your own account."})
        instance.is_active = False
        instance.save(update_fields=["is_active"])
        audit.record(self.request, "user.deactivated", target=instance)

    @action(detail=True, methods=["post"], url_path="set-password")
    def set_password(self, request, pk=None):
        user = self.get_object()
        serializer = SetPasswordSerializer(data=request.data, context={"user": user})
        serializer.is_valid(raise_exception=True)
        user.set_password(serializer.validated_data["new_password"])
        user.save(update_fields=["password"])
        audit.record(request, "user.password_reset", target=user)
        return Response(status=status.HTTP_204_NO_CONTENT)
