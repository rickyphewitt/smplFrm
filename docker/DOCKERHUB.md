# smplFrm

Self-hosted digital photo frame. Point any browser (old tablet, TV, Pi) at it and it shows photos from your own folders. Weather (no API key), clock, Spotify now playing.

**Source, issues, docs:** https://github.com/rickyphewitt/smplFrm
Images are built by GitHub Actions in that repo and carry signed build provenance.

## Quick start

See the [README](https://github.com/rickyphewitt/smplFrm#docker-compose) for the full `compose.yaml` (app + Redis).

## Tags

| Tag | What it is |
|-----|------------|
| `v0.6.0` | Current release. Pin a release tag. |
| `latest` | Newest commit on `main`. Pin a release tag instead. |
| `main` | Newest commit on `main`. For testing. |
| `pr-<number>` | Pull request builds. For testing. |

## Verify an image

    gh attestation verify oci://dke39vsh3gghs/smplfrm:v0.6.0 \
      --owner rickyphewitt \
      --signer-workflow rickyphewitt/smplFrm/.github/workflows/docker.yml

**Security:** LAN only for now; the API has no auth yet (#184). Report issues privately: https://github.com/rickyphewitt/smplFrm/security/advisories/new
License: Apache-2.0
