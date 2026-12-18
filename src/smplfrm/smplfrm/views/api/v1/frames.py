"""Frame API views: frames, their groups, statuses and states.

Frames are created only by the frame page, never through the API, so there
is no POST on frames. A frame's details, flags and group are replaced with a
complete PUT. Frame groups are created, replaced and deleted here. PATCH is
never routed and answers 405.
"""

from django.core.exceptions import PermissionDenied
from django.http import Http404
from django.utils.cache import add_never_cache_headers
from rest_framework import mixins, status, viewsets
from rest_framework.response import Response

from smplfrm.jsonapi import jsonapi_exception_handler, StrictQueryMixin
from smplfrm.jsonapi.exceptions import BadRequestError, InvalidQueryParameterError
from smplfrm.models import Config, FrameGroup, FrameState
from smplfrm.services.frame_group_service import (
    FrameGroupNameTaken,
    FrameGroupService,
)
from smplfrm.services.frame_settings_resolver import FrameSettingsResolver
from smplfrm.services.frame_service import FrameNameTaken, FrameService
from smplfrm.views.serializers.v1.frame_serializer import (
    FrameGroupSerializer,
    FrameSerializer,
    FrameStateSerializer,
    FrameStatusSerializer,
)

from smplfrm.views.serializers.v1.library_filter_rules.relationships import (
    relationship_id,
)

_STATES = {choice for choice, _ in FrameState.STATE_CHOICES}


def _to_one(request, name, resource_type, required_code):
    """The id a to-one relationship names, or None for ``data: null``.

    Raises 400 ``required_code`` when the relationship is missing, and 400
    with the same code when it names another type.
    """
    if name not in request.data:
        raise BadRequestError(
            detail=f"{name} is required; send data: null for none",
            code=required_code,
        )
    value = request.data[name]
    if value is None:
        return None
    ext_id = relationship_id(request.data, name)
    if ext_id is None or value.get("type") != resource_type:
        raise BadRequestError(
            detail=f"{name} must name a {resource_type} resource",
            code=required_code,
        )
    return ext_id


class _FrameViewSetBase(StrictQueryMixin, viewsets.GenericViewSet):
    lookup_field = "external_id"
    allowed_query_params = {"page[number]"}

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.service = FrameService()

    def get_exception_handler(self):
        return jsonapi_exception_handler

    def get_object(self):
        """Return 403 instead of 404 to prevent resource enumeration."""
        try:
            return super().get_object()
        except Http404:
            raise PermissionDenied("Access denied")


class FrameViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin, _FrameViewSetBase):
    """JSON:API frames endpoint.

    Supports:
    - GET /frames - live frames, pending first, then by name (paginated)
    - GET /frames?filter[state]=pending|active|blocked - by current state
    - GET /frames?filter[group]={group id}|none - by group, or ungrouped
    - GET /frames/{external_id} - detail
    - PUT /frames/{external_id} - replace name, description, device type,
      flags and the ``group`` relationship (``data: null`` for none). The
      flags are stored as sent; a new device type does not reset them

    Security:
    - Returns 403 for unknown or removed ids to prevent enumeration
    - The credential hash is never serialized
    """

    serializer_class = FrameSerializer
    resource_name = "frames"
    allowed_filters = {"state", "group"}

    def get_queryset(self):
        state = self.request.query_params.get("filter[state]")
        if state is not None and state not in _STATES:
            raise InvalidQueryParameterError("filter[state]")
        return self.service.list_for_api(
            state=state, group=self.request.query_params.get("filter[group]")
        )

    def update(self, request, *args, **kwargs):
        frame = self.get_object()
        serializer = self.get_serializer(frame, data=request.data)
        serializer.is_valid(raise_exception=True)
        group_id = _to_one(request, "group", "frame_groups", "frame_group_invalid")
        group = None
        if group_id is not None:
            try:
                group = FrameGroupService().read(group_id)
            except FrameGroup.DoesNotExist:
                raise BadRequestError(
                    detail="group names no frame group", code="frame_group_invalid"
                )
        try:
            frame = self.service.replace(frame, serializer.validated_data, group)
        except FrameNameTaken as e:
            raise BadRequestError(detail=e.detail, code=e.code) from e
        return Response(self.get_serializer(self.get_object()).data)


class FrameGroupViewSet(
    mixins.ListModelMixin, mixins.RetrieveModelMixin, _FrameViewSetBase
):
    """JSON:API frame groups endpoint.

    Supports:
    - GET /frame_groups - groups by name (paginated)
    - GET /frame_groups/{external_id} - detail
    - POST /frame_groups - create; ``name`` and the ``config`` relationship
      are required
    - PUT /frame_groups/{external_id} - replace name and config
    - DELETE /frame_groups/{external_id} - delete; its frames become
      ungrouped and show the active config

    ``frames`` is read-only: a frame joins a group through its own
    ``group``.
    """

    serializer_class = FrameGroupSerializer
    resource_name = "frame_groups"

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.group_service = FrameGroupService()

    def _validate_query_params(self, request):
        """Reject any filter[...] parameter.

        StrictQueryMixin passes filter[field] through unless allowed_filters
        restricts it, which suits routes with at least one approved filter.
        Frame groups approve none, so every filter[...] parameter is
        rejected the same way an unknown parameter would be.
        """
        for param in request.query_params:
            if param.startswith("filter[") and param.endswith("]"):
                raise InvalidQueryParameterError(param)
        super()._validate_query_params(request)

    def get_queryset(self):
        return self.group_service.list_for_api()

    def _config(self, request):
        ext_id = _to_one(request, "config", "configs", "config_invalid")
        config = None
        if ext_id is not None:
            config = Config.objects.filter(external_id=ext_id, deleted=False).first()
        if config is None:
            raise BadRequestError(
                detail="config must name a configuration", code="config_invalid"
            )
        return config

    def create(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        config = self._config(request)
        try:
            group = self.group_service.create(
                {"name": serializer.validated_data["name"], "config": config}
            )
        except FrameGroupNameTaken as e:
            raise BadRequestError(detail=e.detail, code=e.code) from e
        return Response(self.get_serializer(group).data, status=status.HTTP_201_CREATED)

    def update(self, request, *args, **kwargs):
        group = self.get_object()
        serializer = self.get_serializer(group, data=request.data)
        serializer.is_valid(raise_exception=True)
        config = self._config(request)
        try:
            group = self.group_service.replace(
                group, serializer.validated_data["name"], config
            )
        except FrameGroupNameTaken as e:
            raise BadRequestError(detail=e.detail, code=e.code) from e
        return Response(self.get_serializer(group).data)

    def destroy(self, request, *args, **kwargs):
        self.group_service.delete(self.get_object().external_id)
        return Response(status=status.HTTP_204_NO_CONTENT)


class FrameStatusViewSet(
    mixins.ListModelMixin, mixins.RetrieveModelMixin, _FrameViewSetBase
):
    """JSON:API frame statuses endpoint.

    Supports:
    - GET /frame_statuses - one status per live frame, in the frames order
    - GET /frame_statuses?filter[frame]={frame id}
    - GET /frame_statuses/{external_id} - detail; the id is the status's
      own id, not the frame's

    ``health`` is worked out on read from last-seen, the photo refresh
    interval and the page visibility.
    """

    serializer_class = FrameStatusSerializer
    resource_name = "frame_statuses"
    allowed_filters = {"frame"}

    def get_queryset(self):
        return self.service.list_statuses_for_api(
            frame_ext_id=self.request.query_params.get("filter[frame]")
        )

    def get_serializer_context(self):
        context = super().get_serializer_context()
        # Each frame's health uses the refresh interval of the config it
        # shows. One resolver serves the whole page, so frames that show the
        # same config read it once.
        resolver = FrameSettingsResolver()
        context["refresh_interval_ms"] = lambda frame: (
            resolver.for_frame(frame).image_refresh_interval
        )
        return context


class FrameStateViewSet(
    mixins.ListModelMixin, mixins.RetrieveModelMixin, _FrameViewSetBase
):
    """JSON:API frame state endpoint: the states of one frame.

    A state has its own id, separate from the frame's. A state change adds a
    new state, so the newest is the frame's current state.

    Supports:
    - GET /frame_states?filter[frame]={frame id} - that frame's states,
      newest first; the frame page knows its id from ``data-frame-id``.
      The filter is required (400 ``filter_required``); an unknown frame
      gives an empty list
    - GET /frame_states/{state id} - one state; an unknown id answers 403

    ``filter[frame]`` is the only query parameter, on the collection only.
    The response is never cached: a frame polls it to see changes.
    """

    serializer_class = FrameStateSerializer
    resource_name = "frame_states"
    allowed_query_params = set()
    allowed_filters = {"frame"}

    def _validate_query_params(self, request):
        """``filter[frame]`` picks the frame on the collection only; a detail
        route names its state already, so any filter there is rejected."""
        if self.action == "retrieve":
            for param in request.query_params:
                raise InvalidQueryParameterError(param)
        super()._validate_query_params(request)

    def get_queryset(self):
        if self.action != "list":
            return self.service.list_states_for_api()
        frame_ext_id = self.request.query_params.get("filter[frame]")
        if frame_ext_id is None:
            raise BadRequestError(
                detail="filter[frame] is required", code="filter_required"
            )
        return self.service.list_states_for_api(frame_ext_id=frame_ext_id)

    def paginate_queryset(self, queryset):
        # A frame has few states so far, so the list is not paged. Revisit
        # paging when state changes start adding rows.
        return None

    def finalize_response(self, request, response, *args, **kwargs):
        response = super().finalize_response(request, response, *args, **kwargs)
        add_never_cache_headers(response)
        return response
