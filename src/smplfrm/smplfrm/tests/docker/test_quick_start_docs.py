"""The quick-start compose.yaml in the docs must stay copy-ready.

New users copy the README compose file as is. It must match the copy in
docs/Docker.md (the wiki page), pin the tag that docker/DOCKERHUB.md calls the
current release, keep the database on a volume, and the README must state the
real defaults that settings.py falls back to.
"""

import ast
import re
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[5]
README = REPO_ROOT / "README.md"
DOCKER_DOC = REPO_ROOT / "docs" / "Docker.md"
DOCKERHUB = REPO_ROOT / "docker" / "DOCKERHUB.md"
SETTINGS = REPO_ROOT / "src" / "smplfrm" / "smplfrm" / "settings.py"

YAML_BLOCK = re.compile(r"```yaml\n(.*?)```", re.S)


def _quick_start(path):
    blocks = [b for b in YAML_BLOCK.findall(path.read_text()) if "x-smpl-frm" in b]
    assert len(blocks) == 1, f"{path.name}: expected one quick-start block"
    return blocks[0]


def _settings_default(name):
    """The fallback in settings.py's os.getenv(name, default) call."""
    for node in ast.walk(ast.parse(SETTINGS.read_text())):
        if (
            isinstance(node, ast.Call)
            and getattr(node.func, "attr", None) == "getenv"
            and isinstance(node.args[0], ast.Constant)
            and node.args[0].value == name
        ):
            return node.args[1].value
    raise AssertionError(f"no os.getenv({name!r}, ...) in settings.py")


def test_readme_and_docker_doc_share_one_quick_start():
    assert _quick_start(README) == _quick_start(DOCKER_DOC)


def test_quick_start_pins_the_current_release():
    images = re.findall(r"image: (\S+)", _quick_start(README))
    smplfrm = [i for i in images if i.startswith("smplfrm/")]
    assert smplfrm, "quick start has no smplfrm image"
    tag = re.fullmatch(r"smplfrm/smplfrm:(v\d+\.\d+\.\d+)", smplfrm[0]).group(1)
    assert f"| `{tag}` | Current release." in DOCKERHUB.read_text()


def test_quick_start_keeps_data_and_restarts():
    block = _quick_start(README)
    assert "- smplfrm-db:/app/src/smplfrm/db" in block
    # Once in the shared smplFrm settings, once on cache.
    assert block.count("restart: unless-stopped") == 2
    for role in ("web", "worker", "beat"):
        assert f"command: {role}" in block
    for name in ("SMPL_FRM_HOST", "DJANGO_SECRET_KEY", "REDIS_PASSWORD"):
        assert f"{name}:" in block


def test_readme_names_only_the_smplfrm_image():
    text = README.read_text()
    assert "dke39vsh3gghs" not in text
    for image in re.findall(r"image: (\S+)", text):
        assert image.startswith(("smplfrm/smplfrm:", "redis:")), image


def test_readme_default_passwords_match_settings():
    text = README.read_text()
    for name in ("DJANGO_SECRET_KEY", "REDIS_PASSWORD"):
        default = _settings_default(name)
        assert f"| `{name}` | `{default}`" in text, name
