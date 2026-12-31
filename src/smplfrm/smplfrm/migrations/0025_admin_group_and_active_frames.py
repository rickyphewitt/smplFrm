from django.db import migrations
from django.utils import timezone


def make_admin_role(apps, schema_editor):
    """Creates the ``admin`` group, which is how the administrator role is kept,
    and the row that gives it its public id."""
    Group = apps.get_model("auth", "Group")
    Role = apps.get_model("accounts", "Role")
    group, _ = Group.objects.get_or_create(name="admin")
    Role.objects.get_or_create(group=group)


def approve_live_pending_frames(apps, schema_editor):
    """Makes every live frame that is still pending active.

    From this version on a new browser has to be approved before it may read
    photos. Frames that already exist have been reading photos all along, so
    they are approved here and no screen goes dark on the upgrade. A blocked
    frame stays blocked and a removed frame is left alone. Each frame gets one
    new ``active`` state row, the same row the approval step writes, and its
    cached copy is dropped so no frame answers from a stale ``pending`` copy.
    """
    Frame = apps.get_model("smplfrm", "Frame")
    FrameState = apps.get_model("smplfrm", "FrameState")
    now = timezone.now()
    changed = []
    for frame in Frame.objects.filter(deleted=False):
        newest = (
            FrameState.objects.filter(frame=frame, deleted=False)
            .order_by("-created", "-pk")
            .first()
        )
        if newest is None or newest.state != "pending":
            continue
        FrameState.objects.create(frame=frame, state="active", approved_at=now)
        changed.append(frame)

    # The cache drop is the one thing taken from the live service: the key
    # format lives in one place. It reads only the credential hash, so the
    # historic model works, and it never raises when the cache is down.
    from smplfrm.services.frame_service import FrameService

    for frame in changed:
        FrameService.forget(frame)


class Migration(migrations.Migration):
    dependencies = [
        ("smplfrm", "0024_setup_tables"),
        ("accounts", "0002_role"),
    ]

    operations = [
        # Going back leaves the group and the frames as they are: an approved
        # frame cannot be told from one that was approved by hand.
        migrations.RunPython(make_admin_role, migrations.RunPython.noop),
        migrations.RunPython(approve_live_pending_frames, migrations.RunPython.noop),
    ]
