"""Frame API views: frames, their statuses, and the states of a frame.

Frames are created only by the frame page, never through the API, so there
is no POST. These routes are read-only for now; PATCH, PUT, POST and DELETE
answer 405.
"""

from django.core.exceptions import PermissionDenied
from django.http import Http404
from django.utils.cache import add_never_cache_headers
from rest_framework import mixins, viewsets

from smplfrm.jsonapi import jsonapi_exception_handler, StrictQueryMixin
from smplfrm.jsonapi.exceptions import BadRequestError, InvalidQueryParameterError
from smplfrm.models import FrameState
from smplfrm.services.frame_settings_resolver import FrameSettingsResolver
from smplfrm.services.frame_service import FrameService
from smplfrm.views.serializers.v1.frame_serializer import (
    FrameSerializer,
    FrameStateSerializer,
    FrameStatusSerializer,
)

_STATES = {choice for choice, _ in FrameState.STATE_CHOICES}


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
    - GET /frames/{external_id} - detail

    Security:
    - Returns 403 for unknown or removed ids to prevent enumeration
    - The credential hash is never serialized
    """

    serializer_class = FrameSerializer
    resource_name = "frames"
    allowed_filters = {"state"}

    def get_queryset(self):
        state = self.request.query_params.get("filter[state]")
        if state is not None and state not in _STATES:
            raise InvalidQueryParameterError("filter[state]")
        return self.service.list_for_api(state=state)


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
