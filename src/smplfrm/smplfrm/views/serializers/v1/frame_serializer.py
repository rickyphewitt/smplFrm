"""JSON:API serializers for frames, their statuses and a frame's own state.

The credential hash is never serialized.
"""

from rest_framework_json_api import serializers

from smplfrm.models import Frame, FrameState, FrameStatus
from smplfrm.services.frame_service import FrameService
from smplfrm.views.serializers.v1.image_metadata_serializer import (
    ExternalIdResourceRelatedField,
)


class FrameSerializer(serializers.ModelSerializer):
    """A frame's details. Read-only for now: frames are edited later."""

    id = serializers.CharField(source="external_id", read_only=True)
    status = ExternalIdResourceRelatedField(read_only=True)

    class Meta:
        model = Frame
        resource_name = "frames"
        fields = [
            "id",
            "name",
            "description",
            "device_type",
            "state",
            "keep_awake",
            "touch_enabled",
            "approved_at",
            "created",
            "updated",
            "status",
        ]
        read_only_fields = fields

    included_serializers = {
        "status": "smplfrm.views.serializers.v1.frame_serializer.FrameStatusSerializer",
    }

    class JSONAPIMeta:
        included_resources = []


class FrameStatusSerializer(serializers.ModelSerializer):
    """The latest status of one frame, with its health worked out on read.

    The view passes the photo refresh interval as ``refresh_interval_ms``
    in the serializer context; health depends on it.
    """

    id = serializers.CharField(source="external_id", read_only=True)
    health = serializers.SerializerMethodField()
    frame = ExternalIdResourceRelatedField(read_only=True)

    class Meta:
        model = FrameStatus
        resource_name = "frame_statuses"
        fields = [
            "id",
            "health",
            "last_seen",
            "last_ip",
            "user_agent",
            "reported_at",
            "fullscreen",
            "display_mode",
            "visibility",
            "wake_lock_api",
            "lock",
            "video",
            "video_time",
            "video_muted",
            "video_loop",
            "video_visible",
            "video_pip",
            "frame",
        ]
        read_only_fields = fields

    included_serializers = {
        "frame": "smplfrm.views.serializers.v1.frame_serializer.FrameSerializer",
    }

    class JSONAPIMeta:
        included_resources = []

    def get_health(self, status):
        return FrameService.health(status, self.context["refresh_interval_ms"])


class FrameStateSerializer(serializers.ModelSerializer):
    """What a frame reads about itself.

    The state has its own id. The state, name and flags are read from the
    frame it belongs to.

    shortcut: the pairing code and settings version are always null until
    pairing and live settings changes ship.
    """

    id = serializers.CharField(source="external_id", read_only=True)
    state = serializers.CharField(source="frame.state", read_only=True)
    name = serializers.CharField(source="frame.name", read_only=True)
    keep_awake = serializers.BooleanField(source="frame.keep_awake", read_only=True)
    touch_enabled = serializers.BooleanField(
        source="frame.touch_enabled", read_only=True
    )
    pairing_code = serializers.SerializerMethodField()
    pairing_expires_at = serializers.SerializerMethodField()
    settings_version = serializers.SerializerMethodField()
    frame = ExternalIdResourceRelatedField(read_only=True)

    class Meta:
        model = FrameState
        resource_name = "frame_states"
        fields = [
            "id",
            "state",
            "name",
            "pairing_code",
            "pairing_expires_at",
            "keep_awake",
            "touch_enabled",
            "settings_version",
            "frame",
        ]
        read_only_fields = fields

    included_serializers = {
        "frame": "smplfrm.views.serializers.v1.frame_serializer.FrameSerializer",
    }

    class JSONAPIMeta:
        included_resources = []

    def get_pairing_code(self, state):
        return None

    def get_pairing_expires_at(self, state):
        return None

    def get_settings_version(self, state):
        return None
