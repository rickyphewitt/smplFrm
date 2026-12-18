"""JSON:API serializers for frames, their statuses and the states of a frame.

The credential hash is never serialized.
"""

from rest_framework_json_api import serializers

from smplfrm.models import Config, Frame, FrameGroup, FrameState, FrameStatus
from smplfrm.services.frame_service import FrameService
from smplfrm.services.frame_settings_resolver import FrameSettingsResolver
from smplfrm.views.serializers.v1.image_metadata_serializer import (
    ExternalIdResourceRelatedField,
)


class FrameSerializer(serializers.ModelSerializer):
    """A frame's details, flags and group.

    A PUT must send every writable attribute. The ``group`` relationship is
    read and checked by the view, so here it is output only. Name
    uniqueness is checked by the service.
    """

    id = serializers.CharField(source="external_id", read_only=True)
    name = serializers.CharField(min_length=1, max_length=100)
    description = serializers.CharField(max_length=200, allow_blank=True)
    device_type = serializers.ChoiceField(choices=Frame.DEVICE_TYPE_CHOICES)
    keep_awake = serializers.BooleanField(required=True)
    touch_enabled = serializers.BooleanField(required=True)
    group = ExternalIdResourceRelatedField(read_only=True, model=FrameGroup)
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
            "group",
            "status",
            "state",
        ]
        read_only_fields = ["id", "created", "updated", "group", "status", "state"]
        validators = []

    included_serializers = {
        "group": "smplfrm.views.serializers.v1.frame_serializer.FrameGroupSerializer",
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
    page. ``settings_version`` is filled for pending and active states, so a
    frame picks up config changes before pairing ships; blocked states get
    null.

    shortcut: the pairing code is always null until pairing ships.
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
        if state.state == FrameState.STATE_BLOCKED:
            return None
        resolver = self.context.setdefault("resolver", FrameSettingsResolver())
        return resolver.settings_version(state.frame)


class FrameGroupSerializer(serializers.ModelSerializer):
    """A frame group: its name, the config it shows and its live frames.

    The ``config`` relationship is read and checked by the view; ``frames``
    is output only, since a frame joins a group through its own ``group``.
    Name uniqueness is checked by the service.
    """

    id = serializers.CharField(source="external_id", read_only=True)
    name = serializers.CharField(min_length=1, max_length=100)
    config = ExternalIdResourceRelatedField(read_only=True, model=Config)
    frames = ExternalIdResourceRelatedField(read_only=True, many=True, model=Frame)

    class Meta:
        model = FrameGroup
        resource_name = "frame_groups"
        fields = ["id", "name", "created", "updated", "config", "frames"]
        read_only_fields = ["id", "created", "updated", "config", "frames"]
        validators = []

    included_serializers = {
        "frames": "smplfrm.views.serializers.v1.frame_serializer.FrameSerializer",
    }

    class JSONAPIMeta:
        included_resources = []
