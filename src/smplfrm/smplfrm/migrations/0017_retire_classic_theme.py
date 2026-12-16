from django.db import migrations

RETIRED_THEME_ID = "classic"
REPLACEMENT_THEME_ID = "gallery"


def move_classic_configs_to_gallery(apps, schema_editor):
    """Point every config still set to the retired Classic theme at Gallery.

    The page already renders such a config as Gallery, because resolve()
    falls back to the default theme. Rewriting the stored value as well means
    GET /api/v1/configs returns a theme id that GET /api/v1/themes lists, and
    a client that sends a config back unchanged is not refused for naming a
    theme that no longer exists.
    """
    Config = apps.get_model("smplfrm", "Config")
    Config.objects.filter(theme=RETIRED_THEME_ID).update(theme=REPLACEMENT_THEME_ID)


class Migration(migrations.Migration):
    dependencies = [
        ("smplfrm", "0016_library_filter"),
    ]

    # Going back leaves those configs on Gallery. Gallery is a valid theme in
    # every earlier release, so nothing breaks, and which rows were Classic is
    # not recorded anywhere to restore.
    operations = [
        migrations.RunPython(
            move_classic_configs_to_gallery, reverse_code=migrations.RunPython.noop
        ),
    ]
