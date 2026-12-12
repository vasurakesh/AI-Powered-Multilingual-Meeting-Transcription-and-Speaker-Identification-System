from rest_framework import generics, permissions
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.permissions import IsAdminRole

from . import system
from .health import check_database, check_redis
from .models import AuditLog
from .serializers import AuditLogSerializer


class LivenessView(APIView):
    """Process is up. Used by Docker health checks."""

    authentication_classes = []
    permission_classes = [permissions.AllowAny]

    def get(self, request):
        return Response({"status": "ok"})


class ReadinessView(APIView):
    """Dependencies (database, Redis) are reachable."""

    authentication_classes = []
    permission_classes = [permissions.AllowAny]

    def get(self, request):
        db_ok, db_detail = check_database()
        redis_ok, redis_detail = check_redis()
        ok = db_ok and redis_ok
        return Response(
            {"status": "ok" if ok else "degraded", "database": db_detail, "redis": redis_detail},
            status=200 if ok else 503,
        )


class AuditLogListView(generics.ListAPIView):
    permission_classes = [IsAdminRole]
    serializer_class = AuditLogSerializer

    def get_queryset(self):
        qs = AuditLog.objects.all()
        action = self.request.query_params.get("action")
        if action:
            qs = qs.filter(action=action)
        user = self.request.query_params.get("user")
        if user:
            qs = qs.filter(username=user)
        return qs


class SystemOverviewView(APIView):
    """GET /api/system/ (administrators): effective configuration, workers and disk space."""

    permission_classes = [IsAdminRole]

    def get(self, request):
        return Response(system.overview())
