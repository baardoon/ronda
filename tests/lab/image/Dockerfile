# Builds one disposable "server": systemd, SSH, a small service running v1 and
# a local APT repository that offers v2, so an update is always pending.
ARG BASE=debian:13-slim

FROM debian:13-slim AS packages
RUN apt-get update && apt-get install -y --no-install-recommends gcc libc6-dev apt-utils
COPY pkg /src
RUN /src/build.sh /repo

FROM ${BASE}
# "root" logs in as root and has no sudo at all; "sudo" logs in as an
# unprivileged user.
ARG ACCESS=root
ARG EXTRA=
RUN apt-get update \
 && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
      systemd systemd-sysv openssh-server python3 git $([ "$ACCESS" = sudo ] && echo sudo python3-apt) $EXTRA \
 && rm -f /etc/ssh/ssh_host_*
COPY --from=packages /repo /srv/repo
COPY setup.sh /tmp/setup.sh
RUN sh /tmp/setup.sh "$ACCESS" && rm /tmp/setup.sh
STOPSIGNAL SIGRTMIN+3
CMD ["/lib/systemd/systemd"]
