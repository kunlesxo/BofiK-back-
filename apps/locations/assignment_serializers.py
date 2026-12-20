from rest_framework import serializers

from apps.locations.models import StaffLocationAssignment


def _user_summary(user):
    if user is None:
        return None
    profile = getattr(user, "staffprofile", None)
    return {
        "id": str(user.pk),
        "email": user.email,
        "employee_number": profile.employee_number if profile else None,
    }


def _staff_summary(staff):
    if staff is None:
        return None
    return {
        "id": str(staff.id),
        "employee_number": staff.employee_number,
        "email": staff.user.email,
        "department": staff.department,
        "job_title": staff.job_title,
    }


class AssignmentSerializer(serializers.ModelSerializer):
    staff = serializers.SerializerMethodField()
    location = serializers.SerializerMethodField()
    assigned_by = serializers.SerializerMethodField()
    approved_by = serializers.SerializerMethodField()
    rejected_by = serializers.SerializerMethodField()
    revoked_by = serializers.SerializerMethodField()

    class Meta:
        model = StaffLocationAssignment
        fields = [
            "id",
            "staff",
            "location",
            "assignment_type",
            "status",
            "start_date",
            "end_date",
            "reason",
            "assigned_by",
            "approved_by",
            "approved_at",
            "rejected_by",
            "rejected_at",
            "revoked_by",
            "revoked_at",
            "decision_notes",
            "created_at",
        ]

    def get_staff(self, obj):
        return _staff_summary(obj.staff)

    def get_location(self, obj):
        loc = obj.location
        return {
            "id": str(loc.id),
            "code": loc.code,
            "name": loc.name,
            "location_type": loc.location_type,
        }

    def get_assigned_by(self, obj):
        return _user_summary(obj.assigned_by)

    def get_approved_by(self, obj):
        return _user_summary(obj.approved_by)

    def get_rejected_by(self, obj):
        return _user_summary(obj.rejected_by)

    def get_revoked_by(self, obj):
        return _user_summary(obj.revoked_by)


class AssignmentRequestSerializer(serializers.Serializer):
    staff_id = serializers.UUIDField()
    location_id = serializers.UUIDField()
    assignment_type = serializers.ChoiceField(
        choices=StaffLocationAssignment.AssignmentType.choices
    )
    start_date = serializers.DateField()
    end_date = serializers.DateField(required=False, allow_null=True)
    reason = serializers.CharField(required=False, allow_blank=True, default="")


class DecisionSerializer(serializers.Serializer):
    notes = serializers.CharField(required=False, allow_blank=True, default="")


class RevocationSerializer(serializers.Serializer):
    reason = serializers.CharField(required=True, allow_blank=False)


class RejectionSerializer(serializers.Serializer):
    reason = serializers.CharField(required=True, allow_blank=False)
