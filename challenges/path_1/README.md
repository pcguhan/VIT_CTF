# Path Traversal 1 startup repair

The uploaded `path_1:latest` image runs as UID/GID 10001, but `/app` belongs to
root and it attempts to create `/app/reports` at startup. It exited with
`PermissionError`, leaving its advertised URL unreachable.

The Dockerfile creates only the required reports directory and gives it to the
existing non-root user. The original uploaded image was preserved locally as
`path_1:before-permissions-fix`; do not overwrite that backup with a repaired image.

To rebuild after the original image has been preserved:

```sh
docker build -t path_1:latest challenges/path_1
```

The crashed user-1/challenge-1 instance was replaced through the existing
orchestrator. Its replacement returned HTTP 200 from Windows at its published
localhost port and remained running as `10001:10001`. New instances use the
repaired `path_1:latest` image. The usual instance expiry still applies.
