"""
URL configuration for smplfrm project.

The `urlpatterns` list routes URLs to views. For more information please see:
    https://docs.djangoproject.com/en/4.2/topics/http/urls/
Examples:
Function views
    1. Add an import:  from my_app import views
    2. Add a URL to urlpatterns:  path('', views.home, name='home')
Class-based views
    1. Add an import:  from other_app.views import Home
    2. Add a URL to urlpatterns:  path('', Home.as_view(), name='home')
Including another URLconf
    1. Import the include() function: from django.urls import include, path
    2. Add a URL to urlpatterns:  path('blog/', include('blog.urls'))
"""

from django.conf import settings
from django.conf.urls.static import static
from django.urls import path, include
from rest_framework import routers

from smplfrm.views.api.v1 import (
    images,
    images_metadata,
    config,
    frames,
    tasks,
    plugins,
    themes,
    tags,
    library_filters,
    library_filter_rules,
    library_filter_settings,
    sessions,
    setups,
    users,
    passwords,
    roles,
)
from smplfrm.views import health
from smplfrm.views.index_view import IndexView
from smplfrm.plugins import get_plugin_router

api_v1_router = routers.DefaultRouter(trailing_slash=False)
api_v1_router.include_root_view = False

api_v1_router.register(r"images", images.Images, basename="images")
api_v1_router.register(
    r"images_metadata", images_metadata.ImagesMetadata, basename="images_metadata"
)
api_v1_router.register(r"configs", config.ConfigViewSet, basename="configs")
api_v1_router.register(r"tasks", tasks.TaskViewSet, basename="tasks")
api_v1_router.register(r"plugins", plugins.PluginViewSet, basename="plugins")
api_v1_router.register(r"themes", themes.ThemeViewSet, basename="themes")
api_v1_router.register(r"tags", tags.TagViewSet, basename="tags")
api_v1_router.register(
    r"library_filters", library_filters.LibraryFilterViewSet, basename="library_filters"
)
api_v1_router.register(
    r"library_filter_rules",
    library_filter_rules.LibraryFilterRuleViewSet,
    basename="library_filter_rules",
)
api_v1_router.register(
    r"library_filter_settings",
    library_filter_settings.LibraryFilterSettingsViewSet,
    basename="library_filter_settings",
)

api_v1_router.register(r"frames", frames.FrameViewSet, basename="frames")
api_v1_router.register(
    r"frame_groups", frames.FrameGroupViewSet, basename="frame_groups"
)
api_v1_router.register(
    r"frame_statuses", frames.FrameStatusViewSet, basename="frame_statuses"
)
api_v1_router.register(
    r"frame_states", frames.FrameStateViewSet, basename="frame_states"
)

api_v1_router.register(r"sessions", sessions.SessionViewSet, basename="sessions")
api_v1_router.register(r"users", users.UserViewSet, basename="users")
api_v1_router.register(r"roles", roles.RoleViewSet, basename="roles")

api_v1_plugins_router = get_plugin_router()

handler400 = "smplfrm.views.errors.bad_request"

urlpatterns = [
    # Docker health routes: outside /api/v1, no auth, no throttle.
    path("health", health.health, name="health"),
    path("ready", health.ready, name="ready"),
    path("api/v1/login", sessions.LoginView.as_view(), name="login"),
    path("api/v1/logout", sessions.LogoutView.as_view(), name="logout"),
    path("api/v1/setups", setups.SetupView.as_view(), name="setups"),
    path(
        "api/v1/passwords/<str:external_id>",
        passwords.PasswordView.as_view(),
        name="passwords",
    ),
    path("api/v1/plugins/", include(api_v1_plugins_router.urls)),
    path("api/v1/", include(api_v1_router.urls)),
    path("", IndexView.as_view()),
] + static(settings.STATIC_URL, document_root=settings.STATIC_ROOT)
