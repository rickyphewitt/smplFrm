"""JSON:API serializers for frames, their statuses and the states of a frame.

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
    # The frame's current state; the state values live there only.
    state = ExternalIdResourceRelatedField(
        source="current_state", read_only=True, model=FrameState
    )

    class Meta:
        model = Frame
        resource_name = "frames"
        fields = [
            "id",
            "name",
            "description",
            "device_type",
            "keep_awake",
            "touch_enabled",
            "created",
            "updated",
            "status",
            "state",
        ]
        read_only_fields = fields

    included_serializers = {
        "status": "smplfrm.views.serializers.v1.frame_serializer.FrameStatusSerializer",
        "state": "smplfrm.views.serializers.v1.frame_serializer.FrameStateSerializer",
    }

    class JSONAPIMeta:
        included_resources = []


class FrameStatusSerializer(serializers.ModelSerializer):
    """The latest status of one frame, with its health worked out on read.

    The view passes ``refresh_interval_ms`` in the serializer context: a
    function from a frame to the photo refresh interval of the config it
    shows. Health depends on it.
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
        return FrameService.health(
            status, self.context["refresh_interval_ms"](status.frame)
        )


class FrameStateSerializer(serializers.ModelSerializer):
    """One state of a frame: pending, active or blocked, with its own id.

    Name and flags are not repeated here; they are on the frame and in the
    page.

    shortcut: the pairing code and settings version are always null until
    pairing and live settings changes ship.
    """

    id = serializers.CharField(source="external_id", read_only=True)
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
            "approved_at",
            "pairing_code",
            "pairing_expires_at",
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
