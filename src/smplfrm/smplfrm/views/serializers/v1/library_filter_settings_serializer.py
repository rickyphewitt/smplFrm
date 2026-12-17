"""JSON:API serializer for the library filter settings resource."""

from rest_framework_json_api import serializers

from smplfrm.models import LibraryFilterSettings


class FilteringEnabledField(serializers.BooleanField):
    """``enabled``: whether the active config links a library filter."""

    def get_attribute(self, instance):
        from smplfrm.services import LibraryFilterSettingsService

        return LibraryFilterSettingsService.is_enabled()


class LibraryFilterSettingsSerializer(serializers.ModelSerializer):
    """Serializer for the single settings row. Only ``enabled`` is writable."""

    id = serializers.CharField(source="external_id", read_only=True)
    enabled = FilteringEnabledField(required=True)

    class Meta:
        model = LibraryFilterSettings
        resource_name = "library_filter_settings"
        fields = ["id", "enabled", "created", "updated"]
        read_only_fields = ["id", "created", "updated"]
