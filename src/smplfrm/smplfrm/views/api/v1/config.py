"""Config API views.

Provides JSON:API endpoints for config list, detail, create, update, and delete.
Partial update is forbidden.
"""

import logging

from django.core.exceptions import PermissionDenied
from django.http import Http404
from rest_framework import viewsets, status
from rest_framework.response import Response

from smplfrm.jsonapi import jsonapi_exception_handler
from smplfrm.jsonapi.exceptions import (
    BadRequestError,
    ConflictError,
    format_jsonapi_error,
    format_jsonapi_errors_response,
)
from smplfrm.models import Config
from smplfrm.services import LibraryFilterService
from smplfrm.services.config_service import (
    ConfigInUse,
    ConfigLimitExceeded,
    ConfigService,
    PRESET_PREFIX,
    SourceConfigInvalid,
)
from smplfrm.services.library_filter.exceptions import LibraryFilterError
from smplfrm.views.api.v1.library_filter_errors import to_api_error
from smplfrm.views.serializers.v1.config_serializer import (
    ConfigSerializer,
)
from smplfrm.views.serializers.v1.library_filter_rules.relationships import (
    relationship_id,
)

logger = logging.getLogger(__name__)


# Config fields a POST may set. The name is made by the server, and the
# library filter is read from its relationship.
_CREATE_FIELDS = {
    field.name
    for field in Config._meta.concrete_fields
    if field.name
    not in {"id", "external_id", "created", "updated", "deleted", "library_filter"}
}


class ConfigViewSet(viewsets.ModelViewSet):
    """JSON:API Config endpoint.

    Supports:
    - GET /configs - list all configs (paginated)
    - GET /configs/{external_id} - config detail
    - POST /configs - create custom config (name generated server-side)
    - PUT /configs/{external_id} - full update (set is_active=true to activate)

    POST and PUT must send the ``library_filter_enabled`` switch and name the
    config's ``library_filter`` relationship, with ``data: null`` for none
    (complete PUT).
    - DELETE /configs/{external_id} - delete custom config; 409
      config_in_use while a frame group shows it

    A POST may name the preset it copies in an optional ``source_config``
    relationship: the copy then takes the preset's is_active, and every
    frame group on the preset moves to the copy.

    Forbidden:
    - PATCH (partial update)
    - PUT/DELETE on system-managed configs (smplFrm prefix)

    Security:
    - Returns 403 for non-existent resources to prevent enumeration attacks
    """

    queryset = Config.objects.select_related("library_filter")
    serializer_class = ConfigSerializer
    lookup_field = "external_id"
    resource_name = "configs"

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.service = ConfigService()

    def get_exception_handler(self):
        return jsonapi_exception_handler

    def get_object(self):
        """Return 403 instead of 404 to prevent resource enumeration."""
        try:
            return super().get_object()
        except Http404:
            raise PermissionDenied("Access denied")

    def create(self, request, *args, **kwargs):
        """Create a new custom config.

        Name is always generated server-side as custom-{timestamp}.
        If is_active=true, deactivates the current active config.
        """
        # JSON:API parser flattens data.attributes and relationships into
        # request.data. Only config fields go on to the service; unknown
        # members are ignored, as on the other routes.
        data = {
            key: value for key, value in request.data.items() if key in _CREATE_FIELDS
        }
        data["library_filter"] = self._library_filter(request)
        source = self._source_config(request.data.get("source_config"))
        # The serializer checks this on PUT; POST skips the serializer.
        if not isinstance(data.get("library_filter_enabled"), bool):
            raise BadRequestError(
                detail="library_filter_enabled is required and must be a boolean",
                code="validation_error",
            )

        try:
            config = self.service.create(data, source=source)
        except SourceConfigInvalid as e:
            raise BadRequestError(detail=e.detail, code=e.code) from e
        except ConfigLimitExceeded as e:
            logger.warning("Config create rejected: %s", e)
            return Response(
                format_jsonapi_errors_response(
                    [format_jsonapi_error(400, e.code, e.detail)]
                ),
                status=status.HTTP_400_BAD_REQUEST,
            )
        except Exception as e:
            logger.error(
                "Unexpected error during config creation: %s", e, exc_info=True
            )
            return Response(
                format_jsonapi_errors_response(
                    [
                        format_jsonapi_error(
                            500, "internal_error", "An internal error occurred"
                        )
                    ]
                ),
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )

        serializer = self.get_serializer(config)
        return Response(serializer.data, status=status.HTTP_201_CREATED)

    def update(self, request, *args, **kwargs):
        config = self.get_object()

        serializer = self.get_serializer(config, data=request.data)
        serializer.is_valid(raise_exception=True)

        # Delegate to service - handles system-managed vs custom logic
        updated_config = self.service.update(
            config,
            serializer.validated_data,
            library_filter=self._library_filter(request),
        )

        return Response(self.get_serializer(updated_config).data)

    @staticmethod
    def _library_filter(request):
        """The live LibraryFilter the request names, or None for ``data: null``.

        Raises 400 ``library_filter_required`` when the relationship is
        missing and ``library_filter_invalid`` when it names no live filter.
        """
        if "library_filter" not in request.data:
            raise BadRequestError(
                detail="library_filter is required; send data: null for no filter",
                code="library_filter_required",
            )
        value = request.data["library_filter"]
        if value is None:
            return None
        ext_id = relationship_id(request.data, "library_filter")
        if ext_id is None or value.get("type") != "library_filters":
            raise BadRequestError(
                detail="library_filter must name a library_filters resource",
                code="library_filter_invalid",
            )
        try:
            return LibraryFilterService().read_live(ext_id)
        except LibraryFilterError as e:
            raise to_api_error(e) from e

    @staticmethod
    def _source_config(value):
        """The preset a POST copies, from its optional ``source_config``
        relationship, or None. A config that is not a live preset answers
        400 ``config_invalid``."""
        if value is None:
            return None
        if not isinstance(value, dict):
            raise BadRequestError(
                detail=SourceConfigInvalid.detail, code=SourceConfigInvalid.code
            )
        ext_id = value.get("id")
        source = None
        if value.get("type") == "configs" and isinstance(ext_id, str):
            source = Config.objects.filter(external_id=ext_id, deleted=False).first()
        if source is None or not source.name.startswith(PRESET_PREFIX):
            raise BadRequestError(
                detail=SourceConfigInvalid.detail, code=SourceConfigInvalid.code
            )
        return source

    def list(self, request, *args, **kwargs):
        queryset = self.service.list()
        page = self.paginate_queryset(queryset)
        if page is not None:
            serializer = self.get_serializer(page, many=True)
            return self.get_paginated_response(serializer.data)
        serializer = self.get_serializer(queryset, many=True)
        return Response(serializer.data)

    def partial_update(self, request, *args, **kwargs):
        raise PermissionDenied(
            "Partial update is not supported. Use PUT for full update."
        )

    def destroy(self, request, *args, **kwargs):
        config = self.get_object()
        if config.name.startswith(PRESET_PREFIX):
            raise PermissionDenied("System-managed configs cannot be deleted")

        try:
            self.service.delete(config.external_id)
        except ConfigInUse as e:
            raise ConflictError(detail=e.detail, code=e.code) from e
        return Response(status=status.HTTP_204_NO_CONTENT)
