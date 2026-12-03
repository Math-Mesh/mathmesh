FROM ubuntu:24.04
RUN apt-get update && apt-get install -y --no-install-recommends ca-certificates curl git zstd && rm -rf /var/lib/apt/lists/* && useradd -m -u 10001 lean
USER lean
ENV HOME=/home/lean PATH=/home/lean/.elan/bin:$PATH
RUN curl -fsSL https://raw.githubusercontent.com/leanprover/elan/master/elan-init.sh -o /tmp/elan-init.sh && sh /tmp/elan-init.sh -y --default-toolchain none && rm /tmp/elan-init.sh
RUN git clone --depth 1 --branch v4.19.0 https://github.com/leanprover-community/mathlib4.git /home/lean/mathlib
WORKDIR /home/lean/mathlib
RUN lake exe cache get && lake env lean --version
ENTRYPOINT ["lake","env","lean"]
