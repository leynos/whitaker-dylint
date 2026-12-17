# The C toolchain for the x86_64 Linux release binaries.
#
# Rust's own compiler comes from `.github/scripts/dylint_binaries/toolchain`, but the linker, the C
# compiler (libgit2 and libz are compiled from C) and libc headers come from the machine that
# builds. This image fixes them: a base image pinned by digest, and packages installed from a
# dated snapshot of the Ubuntu archive. Jammy keeps glibc 2.35 in every update, so the binaries
# need no glibc newer than 2.35.
#
# To change either pin, edit it here and expect the archives to change; see docs/dylint_binaries.md.
FROM ubuntu:22.04@sha256:f8094bc50f643efc04935a4bc01e4050c7e117cfaefc6653c8215aa876f7762f

# The base image has no CA certificates, and the snapshot service redirects plain HTTP to HTTPS, so
# the first step uses the image's own archive sources over HTTP. apt still checks the signatures
# on them against the keyring in the base image. Only the trust store comes from this step; it
# does not touch the compiled output.
RUN apt-get update \
    && apt-get install --yes --no-install-recommends ca-certificates \
    && rm -rf /var/lib/apt/lists/*

# Every other package comes from the snapshot, over HTTPS, with signature checking left on.
RUN rm -f /etc/apt/sources.list /etc/apt/sources.list.d/* \
    && printf '%s\n' \
        'Types: deb' \
        'URIs: https://snapshot.ubuntu.com/ubuntu/20261216T000000Z' \
        'Suites: jammy jammy-updates jammy-security' \
        'Components: main universe' \
        'Signed-By: /usr/share/keyrings/ubuntu-archive-keyring.gpg' \
        > /etc/apt/sources.list.d/snapshot.sources \
    && apt-get update \
    && apt-get install --yes --no-install-recommends build-essential git pkg-config \
    && rm -rf /var/lib/apt/lists/*
