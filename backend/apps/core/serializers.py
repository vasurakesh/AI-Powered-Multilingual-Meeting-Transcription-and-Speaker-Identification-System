from rest_framework import serializers

from .models import AuditLog


class AuditLogSerializer(serializers.ModelSerializer):
    class Meta:
        model = AuditLog
        fields = ["id", "username", "action", "target_type", "target_id", "ip_address", "metadata", "created_at"]
        read_only_fields = fields
