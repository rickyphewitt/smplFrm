"""JSON:API serializers for first-run setup.

The setup is shown by its public id and the time its cookie stops working. The
code, its hash, the cookie value and any user never appear.
"""

from rest_framework import serializers as drf_serializers
from rest_framework_json_api import serializers

from smplfrm.models import SetupCode
from smplfrm.views.serializers.v1.request_fields import StrictTextField


class SetupSerializer(serializers.ModelSerializer):
    """A setup as the API shows it. The object needs an ``expires_at`` set by the
    caller: the time the cookie it was just given stops working."""

    id = serializers.CharField(source="external_id", read_only=True)
    expires = serializers.DateTimeField(source="expires_at", read_only=True)

    class Meta:
        model = SetupCode
        resource_name = "setups"
        fields = ["id", "expires"]
        read_only_fields = fields

    included_serializers = {}

    class JSONAPIMeta:
        included_resources = []


class SetupRequestSerializer(drf_serializers.Serializer):
    """The body of a setup request: the setup code and nothing else."""

    setup_code = StrictTextField()
