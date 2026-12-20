import logging

from django.db import migrations

logger = logging.getLogger(__name__)

OLD_NAME = "smplFrm Default"
NEW_NAME = "smplFrm"


def rename(apps, old, new):
    """Renames the one config called ``old`` to ``new``, in place.

    Only the name column changes, so the row keeps its id, whether it is
    active, its theme, every setting the user edited, and the frame groups
    that point at it. Config names are unique, so when a config already has
    the target name the row is left as it is: renaming it would fail or
    merge two configs. A missing row means the preset was already renamed or
    removed, and there is nothing to do.
    """
    Config = apps.get_model("smplfrm", "Config")
    row = Config.objects.filter(name=old).first()
    if row is None:
        return
    if Config.objects.filter(name=new).exists():
        logger.warning(
            "Config %r not renamed to %r: a config with that name exists", old, new
        )
        return
    Config.objects.filter(pk=row.pk).update(name=new)


def rename_default_preset(apps, schema_editor):
    rename(apps, OLD_NAME, NEW_NAME)


def restore_default_preset(apps, schema_editor):
    rename(apps, NEW_NAME, OLD_NAME)


class Migration(migrations.Migration):
    dependencies = [
        ("smplfrm", "0021_frame_group"),
    ]

    operations = [
        migrations.RunPython(rename_default_preset, restore_default_preset),
    ]
