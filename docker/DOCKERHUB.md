# smplFrm

Self-hosted digital photo frame. Point any browser (old tablet, TV, Pi) at it and it shows photos from your own folders. Weather (no API key), clock, Spotify now playing.

**Source, issues, docs:** https://github.com/rickyphewitt/smplFrm
Images are built by GitHub Actions in that repo and carry signed build provenance.

## Quick start

See the [README](https://github.com/rickyphewitt/smplFrm#docker-compose) for the full `compose.yaml` (app + Redis).

## Tags

**New name:** `smplfrm/smplfrm` from v0.7.0 on. `v0.6.0` and older are at [`dke39vsh3gghs/smplfrm`](https://hub.docker.com/r/dke39vsh3gghs/smplfrm), which still gets copies of new tags for now. This stops in a later release.

| Tag | What it is |
|-----|------------|
| `v0.7.0` | Current release. Pin a release tag. |
| `v0.7` | Newest `v0.7.x` patch release. |
| `latest` | Newest release. |
| `main` | Newest commit on `main`. For testing. |

Pull request images are in [`smplfrm/smplfrm-pr`](https://hub.docker.com/r/smplfrm/smplfrm-pr) as `pr-<number>`: for testing only, untrusted for fork PRs, deleted when the PR closes.

## Verify an image

    gh attestation verify oci://smplfrm/smplfrm:v0.7.0 \
      --owner rickyphewitt \
      --signer-workflow rickyphewitt/smplFrm/.github/workflows/docker.yml

**Security:** LAN only for now; the API has no auth yet (#184). Report issues privately: https://github.com/rickyphewitt/smplFrm/security/advisories/new
License: Apache-2.0
