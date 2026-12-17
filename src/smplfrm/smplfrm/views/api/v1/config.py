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
    format_jsonapi_error,
    format_jsonapi_errors_response,
)
from smplfrm.models import Config, LibraryFilter
from smplfrm.services.config_service import (
    ConfigLimitExceeded,
    ConfigService,
    PRESET_PREFIX,
)
from smplfrm.views.serializers.v1.config_serializer import (
    ConfigSerializer,
)
from smplfrm.views.serializers.v1.library_filter_rules.relationships import (
    relationship_id,
)

logger = logging.getLogger(__name__)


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
    - DELETE /configs/{external_id} - delete custom config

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
        # JSON:API parser flattens data.attributes into request.data
        data = dict(request.data)
        # Remove fields that shouldn't be in create data
        data.pop("id", None)
        data.pop("type", None)
        data["library_filter"] = self._library_filter(request)
        # The serializer checks this on PUT; POST skips the serializer.
        if not isinstance(data.get("library_filter_enabled"), bool):
            raise BadRequestError(
                detail="library_filter_enabled is required and must be a boolean",
                code="validation_error",
            )

        try:
            config = self.service.create(data)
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
        library_filter = LibraryFilter.objects.filter(
            external_id=ext_id, deleted=False
        ).first()
        if library_filter is None:
            raise BadRequestError(
                detail="library_filter names no library filter",
                code="library_filter_invalid",
            )
        return library_filter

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

        self.service.delete(config.external_id)
        return Response(status=status.HTTP_204_NO_CONTENT)
