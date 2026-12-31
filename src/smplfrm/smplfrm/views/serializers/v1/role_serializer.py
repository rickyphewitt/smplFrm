"""JSON:API serializer for roles.

A role shows its public id and its name, for example ``admin``. The queryset
needs ``select_related("group")`` so the name is read without a query per row.
"""

from accounts.models import Role
from rest_framework_json_api import serializers


class RoleSerializer(serializers.ModelSerializer):
    """A role as the API shows it."""

    id = serializers.CharField(source="external_id", read_only=True)
    name = serializers.CharField(source="group.name", read_only=True)

    class Meta:
        model = Role
        resource_name = "roles"
        fields = ["id", "name"]
        read_only_fields = fields

    included_serializers = {}

    class JSONAPIMeta:
        included_resources = []
