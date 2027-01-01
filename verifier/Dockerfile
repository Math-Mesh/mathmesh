# Private operator tool only. Docker isolation has not been qualified for hostile input.
FROM ubuntu:24.04@sha256:168a88cc61bdd95c8f871e3903d4e0a525e340c2b28a70dadd6d1503ecc7c391 AS patched
ARG TARGETARCH=amd64
RUN test "$TARGETARCH" = amd64 && apt-get update \
    && DEBIAN_FRONTEND=noninteractive apt-get -y --no-install-recommends upgrade \
    && apt-get install -y --no-install-recommends libstdc++6 libgmp10 \
    && rm -rf /var/lib/apt/lists/* && useradd -m -u 10001 lean

FROM patched AS build
RUN apt-get update && apt-get install -y --no-install-recommends ca-certificates curl git zstd && rm -rf /var/lib/apt/lists/*
USER lean
ENV HOME=/home/lean PATH=/home/lean/.elan/bin:$PATH
RUN curl -fsSL --retry 3 https://github.com/leanprover/elan/releases/download/v4.1.2/elan-x86_64-unknown-linux-gnu.tar.gz -o /tmp/elan.tar.gz && echo 'f81c2e48c1588d4612cd2c8851947898a45ac8d72748a07dff3a5694f1cf589b  /tmp/elan.tar.gz' | sha256sum --check && tar -xzf /tmp/elan.tar.gz -C /tmp && /tmp/elan-init -y --no-modify-path --default-toolchain none && rm /tmp/elan.tar.gz /tmp/elan-init
RUN git clone --depth 1 --branch v4.19.0 https://github.com/leanprover-community/mathlib4.git /home/lean/mathlib && test "$(git -C /home/lean/mathlib rev-parse HEAD)" = c44e0c8ee63ca166450922a373c7409c5d26b00b
WORKDIR /home/lean/mathlib
RUN lake exe cache get && lake env lean --version
# Resolve the checked-out library once without shipping the networked build tools.
RUN lake env printenv LEAN_PATH > /home/lean/lean-path \
    && test -s /home/lean/lean-path \
    && test "$(lean --print-prefix)" = /home/lean/.elan/toolchains/leanprover--lean4---v4.19.0

FROM patched
COPY --from=build /home/lean/.elan/toolchains/leanprover--lean4---v4.19.0 /home/lean/.elan/toolchains/leanprover--lean4---v4.19.0
COPY --from=build /home/lean/mathlib /home/lean/mathlib
COPY --from=build /home/lean/lean-path /home/lean/lean-path
USER 10001:10001
ENV HOME=/home/lean
WORKDIR /home/lean/mathlib
RUN test ! -x /usr/bin/git && test ! -x /usr/bin/curl && /home/lean/.elan/toolchains/leanprover--lean4---v4.19.0/bin/lean --version
ENTRYPOINT ["/bin/sh","-ec","export LEAN_PATH=$(cat /home/lean/lean-path); exec /home/lean/.elan/toolchains/leanprover--lean4---v4.19.0/bin/lean \"$@\"","lean"]
