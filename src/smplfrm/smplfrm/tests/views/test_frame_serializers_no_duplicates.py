"""Frames, frame states and frame statuses never repeat a value.

Each value has one home: frame details on ``frames``, pending, active or
blocked on ``frame_states``, and what the screen reports on
``frame_statuses``. The resources point at each other through
relationships instead of copying values.
"""

from django.test import SimpleTestCase
from rest_framework.relations import ManyRelatedField, RelatedField

from smplfrm.views.serializers.v1.frame_serializer import (
    FrameSerializer,
    FrameStateSerializer,
    FrameStatusSerializer,
)

SERIALIZERS = [FrameSerializer, FrameStateSerializer, FrameStatusSerializer]


def attribute_names(serializer_class):
    """Field names sent as attributes: not ``id``, not relationships."""
    return {
        name
        for name, field in serializer_class().fields.items()
        if name != "id" and not isinstance(field, (RelatedField, ManyRelatedField))
    }


class TestNoDuplicateValues(SimpleTestCase):
    def test_no_attribute_name_is_in_two_frame_resources(self):
        for i, first in enumerate(SERIALIZERS):
            for second in SERIALIZERS[i + 1 :]:
                with self.subTest(f"{first.__name__} and {second.__name__}"):
                    self.assertEqual(
                        attribute_names(first) & attribute_names(second), set()
                    )

    def test_state_values_live_on_frame_states_only(self):
        self.assertIn("state", attribute_names(FrameStateSerializer))
        self.assertIn("approved_at", attribute_names(FrameStateSerializer))
        self.assertIn("state", FrameSerializer().fields)
        self.assertIsInstance(FrameSerializer().fields["state"], RelatedField)
