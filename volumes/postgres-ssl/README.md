# PostgreSQL TLS certificate

The original single-host stack in `compose/` mounts this folder into the database container. Place your own `server.crt` and `server.key` here before starting it. They are not part of the repository. See `docs/DEPLOYMENT.md` for how to copy a Let's Encrypt certificate here and set its owner.
