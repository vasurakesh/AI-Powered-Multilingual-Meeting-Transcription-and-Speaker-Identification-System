from rest_framework.permissions import SAFE_METHODS, BasePermission


class MeetingAccess(BasePermission):
    """Owner, shared users and administrators can read; only owner and administrators can change."""

    def has_object_permission(self, request, view, obj):
        if request.method in SAFE_METHODS:
            return obj.can_view(request.user)
        return obj.can_edit(request.user)
