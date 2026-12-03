# Private operator tool only. Docker isolation has not been qualified for hostile input.
FROM ubuntu:24.04
ARG TARGETARCH=amd64
RUN test "$TARGETARCH" = amd64 && apt-get update && apt-get install -y --no-install-recommends ca-certificates curl git zstd && rm -rf /var/lib/apt/lists/* && useradd -m -u 10001 lean
USER lean
ENV HOME=/home/lean PATH=/home/lean/.elan/bin:$PATH
RUN curl -fsSL --retry 3 https://github.com/leanprover/elan/releases/download/v4.1.2/elan-x86_64-unknown-linux-gnu.tar.gz -o /tmp/elan.tar.gz && tar -xzf /tmp/elan.tar.gz -C /tmp && /tmp/elan-init -y --no-modify-path --default-toolchain none && rm /tmp/elan.tar.gz /tmp/elan-init
RUN git clone --depth 1 --branch v4.19.0 https://github.com/leanprover-community/mathlib4.git /home/lean/mathlib && test "$(git -C /home/lean/mathlib rev-parse HEAD)" = c44e0c8ee63ca166450922a373c7409c5d26b00b
WORKDIR /home/lean/mathlib
RUN lake exe cache get && lake env lean --version
ENTRYPOINT ["lake","env","lean"]
