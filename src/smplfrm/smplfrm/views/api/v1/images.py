"""Image API views.

Provides JSON:API endpoints for image list, detail, and next selection.
The display endpoint is exempt from JSON:API (returns binary image/jpeg).

Create, update, and delete are forbidden.
"""

import logging

from django.core.exceptions import PermissionDenied
from django.http import Http404, HttpResponse
from rest_framework import status, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response

from smplfrm.jsonapi import jsonapi_exception_handler, StrictQueryMixin
from smplfrm.models import Image
from smplfrm.services import CacheService, ImageService, ImageManipulationService
from smplfrm.views.serializers.v1.image_serializer import ImageSerializer

logger = logging.getLogger(__name__)

DEFAULT_WIDTH = "100"
DEFAULT_HEIGHT = "100"


class Images(StrictQueryMixin, viewsets.ModelViewSet):
    """JSON:API Image endpoint.

    Supports:
    - GET /images - list all images (paginated, with optional sort=display_priority)
    - GET /images/{external_id} - image detail
    - GET /images/{external_id}/display - binary image (EXEMPT from JSON:API)

    Forbidden:
    - POST (create)
    - PUT (update)
    - PATCH (partial update)
    - DELETE (destroy)

    Security:
    - Returns 403 for non-existent resources to prevent enumeration attacks
    - file_path is never exposed in responses
    """

    serializer_class = ImageSerializer
    lookup_field = "external_id"
    resource_name = "images"

    # Allow page[number], sort, and filter[] query parameters per JSON:API spec
    allowed_query_params = {"page[number]", "sort"}
    # Allow display_priority sort profile only
    allowed_sort_profiles = {"display_priority"}
    # Exempt display_image from JSON:API validation (uses filter[width]/filter[height] params)
    exempt_actions = {"display_image"}

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.service = ImageService()
        self.image_manipulation = ImageManipulationService()
        self.cache_service = CacheService()

    def get_exception_handler(self):
        return jsonapi_exception_handler

    def get_queryset(self):
        """Return queryset with optional sort profile applied."""
        sort_profile = self.request.query_params.get("sort")

        try:
            return self.service.get_ordered_images(sort_profile)
        except ValueError as e:
            # This should be caught by StrictQueryMixin validation,
            # but handle defensively
            logger.error(f"Invalid sort profile: {e}")
            return self.service.get_ordered_images(None)

    def list(self, request, *args, **kwargs):
        """List visible images, adding ``meta.library_count``.

        ``meta.library_count`` is the number of live images in the library
        before the library filter applies. With ``meta.pagination.count`` at
        0 it tells the frame whether the library is empty or the active filter
        matches nothing. A count only, never a path.
        """
        response = super().list(request, *args, **kwargs)
        response.data["meta"]["library_count"] = self.service.library_count()
        return response

    def get_object(self):
        """Return 403 instead of 404 to prevent resource enumeration."""
        try:
            return super().get_object()
        except Http404:
            raise PermissionDenied("Access denied")

    def create(self, request, *args, **kwargs):
        """Create operation is not allowed."""
        return Response(
            {
                "errors": [
                    {
                        "status": "405",
                        "code": "method_not_allowed",
                        "detail": "Image creation is not supported",
                    }
                ]
            },
            status=status.HTTP_405_METHOD_NOT_ALLOWED,
        )

    def update(self, request, *args, **kwargs):
        """Update operation is not allowed."""
        return Response(
            {
                "errors": [
                    {
                        "status": "405",
                        "code": "method_not_allowed",
                        "detail": "Image update is not supported",
                    }
                ]
            },
            status=status.HTTP_405_METHOD_NOT_ALLOWED,
        )

    def partial_update(self, request, *args, **kwargs):
        """Partial update operation is not allowed."""
        return Response(
            {
                "errors": [
                    {
                        "status": "405",
                        "code": "method_not_allowed",
                        "detail": "Image partial update is not supported",
                    }
                ]
            },
            status=status.HTTP_405_METHOD_NOT_ALLOWED,
        )

    def destroy(self, request, *args, **kwargs):
        """Delete operation is not allowed."""
        return Response(
            {
                "errors": [
                    {
                        "status": "405",
                        "code": "method_not_allowed",
                        "detail": "Image deletion is not supported",
                    }
                ]
            },
            status=status.HTTP_405_METHOD_NOT_ALLOWED,
        )

    @action(methods=["get"], detail=True, url_path="display")
    def display_image(self, request, external_id=None):
        """Display an image with optional resizing.

        Response protocol by path (only the first two are JSON:API):

        - `400` JSON:API errors array — `filter[width]`/`filter[height]` failed
          validation. NOT exempt.
        - `200` binary `image/jpeg` — success. EXEMPT (documented in
          `docs/API.md` Protocol Exemptions).
        - `403` empty body — the `external_id` has no matching image, or the
          matching image's file is missing on disk (`FileNotFoundError`).
          EXEMPT (documented in `docs/API.md` Protocol Exemptions). Both
          causes are deliberately collapsed into one indistinguishable
          response to prevent an unauthenticated caller from enumerating
          valid `external_id` values; the distinguishing cause is logged
          server-side at `WARNING` instead. A present-but-corrupt image file
          is NOT covered by this path — it raises an unhandled exception
          (e.g. `PIL.UnidentifiedImageError`) and falls through as a
          sanitized `500`, not this `403`.

        Ordering requirement: dimension validation MUST run before the image
        lookup. If the lookup ran first, a request with invalid dimensions
        would answer `400` for a known id and `403` for an unknown one,
        reopening the same id-existence oracle the `403` response is meant to
        close (merely relocated to the invalid-dimension path). Validating
        first also avoids a database query for malformed input.

        Args:
            request: HTTP request with optional filter[width]/filter[height] parameters
            external_id: External ID of the image

        Returns:
            HTTP response with image data (200), a JSON:API errors array (400),
            an empty-body 403 if the id is unknown or the file is missing, or
            a sanitized 500 if the file is present but unreadable/corrupt.
        """
        width = request.GET.get("filter[width]", DEFAULT_WIDTH)
        height = request.GET.get("filter[height]", DEFAULT_HEIGHT)

        result = ImageManipulationService.validate_dimensions(width, height)
        if result[0] is None:
            return Response(
                {
                    "errors": [
                        {
                            "status": "400",
                            "code": "validation_error",
                            "detail": result[1],
                        }
                    ]
                },
                status=status.HTTP_400_BAD_REQUEST,
            )
        validated_width, validated_height = result

        try:
            image = self.service.read(ext_id=external_id)
        except Image.DoesNotExist:
            image = None
        if not image:
            logger.warning("Display denied: no image for external_id=%s", external_id)
            return HttpResponse(status=403)

        cache_key = self.cache_service.get_image_cache_key(
            image.external_id, height, width
        )
        cached_image = self.cache_service.read(cache_key=cache_key)

        if cached_image is None:
            try:
                cached_image = self.image_manipulation.display(
                    image, validated_height, validated_width
                )
            except FileNotFoundError:
                logger.warning(
                    "Display denied: source file missing for external_id=%s",
                    image.external_id,
                )
                return HttpResponse(status=403)

            self.cache_service.upsert(cache_key=cache_key, cache_data=cached_image)

        self.service.increment_view_count(image)

        response = HttpResponse(status=200, headers={"Content-type": "image/jpeg"})
        response.write(cached_image.tobytes())
        return response

    def perform_create(self, serializer):
        """Create image record from validated data."""
        self.service.create(serializer.validated_data)
