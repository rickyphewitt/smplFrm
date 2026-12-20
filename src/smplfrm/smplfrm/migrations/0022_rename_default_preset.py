import logging

from django.db import migrations

logger = logging.getLogger(__name__)

OLD_NAME = "smplFrm Default"
NEW_NAME = "smplFrm"


def free_name(Config):
    """Returns the first free name of ``custom-smplFrm``, ``custom-smplFrm-2``, ....

    The names do not start with ``smplFrm ``, so the moved config is not
    taken for a built-in preset: it stays editable and deletable. They stay
    far below the 100 characters a config name may have.
    """
    name, n = "custom-smplFrm", 1
    while Config.objects.filter(name=name).exists():
        n += 1
        name = f"custom-smplFrm-{n}"
    return name


def rename_default_preset(apps, schema_editor):
    """Renames the preset ``smplFrm Default`` to ``smplFrm``, in place.

    Only the name column changes, so the row keeps its id, whether it is
    active, its theme, every setting the user edited, and the frame groups
    that point at it. A missing row means the preset was already renamed or
    removed, and there is nothing to do.

    Config names are unique, and the startup sync overwrites whichever config
    is named ``smplFrm`` with the preset's values. So a config of the user's
    that already has that name is renamed out of the way first, keeping its
    id, values, active state and groups.

    The clash is handled only when the old preset row exists. Every earlier
    release creates that row on each start, and the API refuses to delete it,
    so a database without it was edited by hand. There the startup sync
    still treats a config named ``smplFrm`` as the preset, as it always did.
    """
    Config = apps.get_model("smplfrm", "Config")
    preset = Config.objects.filter(name=OLD_NAME).first()
    if preset is None:
        return
    taken = Config.objects.filter(name=NEW_NAME).first()
    if taken is not None:
        moved = free_name(Config)
        logger.warning(
            "A config named %r already exists; renamed it to %r so the preset "
            "can take the name",
            NEW_NAME,
            moved,
        )
        Config.objects.filter(pk=taken.pk).update(name=moved)
    Config.objects.filter(pk=preset.pk).update(name=NEW_NAME)


def restore_default_preset(apps, schema_editor):
    """Gives the preset ``smplFrm`` its old name back when that name is free.

    A user config that the forward step renamed to ``custom-smplFrm`` (or a
    numbered variant) keeps that name; there is no record of its old one, so
    the reverse leaves it alone.

    shortcut: the startup sync recreates ``smplFrm`` right after a reverse, so
    going back and forward again leaves a copy of the preset named
    ``custom-smplFrm``. Rolling back an upgrade means restoring the backup,
    not reversing this migration.
    """
    Config = apps.get_model("smplfrm", "Config")
    preset = Config.objects.filter(name=NEW_NAME).first()
    if preset is None or Config.objects.filter(name=OLD_NAME).exists():
        return
    Config.objects.filter(pk=preset.pk).update(name=OLD_NAME)


class Migration(migrations.Migration):
    dependencies = [
        ("smplfrm", "0021_frame_group"),
    ]

    operations = [
        migrations.RunPython(rename_default_preset, restore_default_preset),
    ]
