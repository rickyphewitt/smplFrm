"""JSON:API parser for smplFrm.

Accepts requests with Content-Type: application/vnd.api+json.
Uses rest_framework_json_api parser to properly unwrap JSON:API documents.
"""

from rest_framework_json_api.parsers import JSONParser as JsonApiPackageParser
from rest_framework_json_api import exceptions
from rest_framework_json_api.utils import get_resource_name


class JsonApiParser(JsonApiPackageParser):
    """Parser that accepts and unwraps application/vnd.api+json requests.

    Extends the package's parser which extracts attributes from the
    JSON:API document structure for use by serializers.

    Supports polymorphic types by checking if the view's serializer has
    a get_accepted_types method.
    """

    @staticmethod
    def parse_relationships(data):
        """Relationships by name, keeping malformed ``data`` values.

        The package drops a relationship whose ``data`` is neither an
        object, a list nor null, so a view cannot tell it from one that was
        never sent. Kept as sent, a view can answer 400 for it instead.
        """
        parsed = JsonApiPackageParser.parse_relationships(data)
        for name, value in (data.get("relationships") or {}).items():
            if name not in parsed and isinstance(value, dict) and "data" in value:
                parsed[name] = value["data"]
        return parsed

    def parse_data(self, result, parser_context):
        """Override to support polymorphic types.

        If the view's serializer defines get_accepted_types(), those types
        are accepted in addition to the default resource name.
        """
        if not isinstance(result, dict) or "data" not in result:
            from rest_framework.exceptions import ParseError

            raise ParseError("Received document does not contain primary data")

        data = result.get("data")
        parser_context = parser_context or {}
        view = parser_context.get("view")
        request = parser_context.get("request")
        method = request and request.method

        # Sanity check
        if not isinstance(data, dict):
            from rest_framework.exceptions import ParseError

            raise ParseError(
                "Received data is not a valid JSON:API Resource Identifier Object"
            )

        # Check for inconsistencies with polymorphic support
        if method in ("PUT", "POST", "PATCH"):
            resource_name = get_resource_name(parser_context)

            # Get accepted types from serializer if available
            accepted_types = self._get_accepted_types(view, resource_name)

            data_type = data.get("type")
            if accepted_types is None:
                # The view validates the type itself (see _get_accepted_types).
                pass
            elif isinstance(accepted_types, str):
                if data_type != accepted_types:
                    raise exceptions.Conflict(
                        f"The resource object's type ({data_type}) is not the type "
                        f"that constitute the collection represented by the endpoint "
                        f"({accepted_types})."
                    )
            elif isinstance(accepted_types, (list, tuple, set)):
                if data_type not in accepted_types:
                    raise exceptions.Conflict(
                        f"The resource object's type ({data_type}) is not the type "
                        f"that constitute the collection represented by the endpoint "
                        f"(one of [{', '.join(accepted_types)}])."
                    )

        # ID validation for PUT/PATCH
        if not data.get("id") and method in ("PATCH", "PUT"):
            from rest_framework.exceptions import ParseError

            raise ParseError(
                "The resource identifier object must contain an 'id' member"
            )

        if method in ("PATCH", "PUT"):
            lookup_url_kwarg = getattr(view, "lookup_url_kwarg", None) or getattr(
                view, "lookup_field", None
            )
            if lookup_url_kwarg and str(data.get("id")) != str(
                view.kwargs[lookup_url_kwarg]
            ):
                raise exceptions.Conflict(
                    f"The resource object's id ({data.get('id')}) does not match "
                    f"url's lookup id ({view.kwargs[lookup_url_kwarg]})."
                )

        # Construct the return data
        parsed_data = {"id": data.get("id")} if "id" in data else {}
        parsed_data["type"] = data.get("type")
        parsed_data.update(self.parse_attributes(data))
        parsed_data.update(self.parse_relationships(data))
        parsed_data.update(self.parse_metadata(result))
        return parsed_data

    def _get_accepted_types(self, view, default_resource_name):
        """Get accepted types from view's serializer or return default.

        Returns None when the view sets ``defer_type_validation = True``.
        Such a view checks ``data.type`` itself so it can answer an unknown
        or changed type with its own stable 400 error code instead of the
        generic 409 Conflict raised here.
        """
        if not view:
            return default_resource_name

        if getattr(view, "defer_type_validation", False):
            return None

        try:
            serializer_class = view.get_serializer_class()
            if hasattr(serializer_class, "get_accepted_types"):
                return serializer_class.get_accepted_types()
        except AttributeError:
            pass

        return default_resource_name
