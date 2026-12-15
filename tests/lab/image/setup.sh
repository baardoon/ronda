#!/bin/sh
# Runs once, while the image is built.
set -eu
access=$1

# Only the local repository stays enabled: the lab is repeatable and works offline.
if command -v apt-get > /dev/null; then
rm -rf /etc/apt/sources.list /etc/apt/sources.list.d/* /var/lib/apt/lists/*
cat > /etc/apt/sources.list <<EOF
deb [trusted=yes] file:/srv/repo stable main
deb [trusted=yes] file:/srv/repo stable-security main
EOF
apt-get update
apt-get install -y lab-app=1.0 lab-lib=1.0
else
rm -rf /etc/yum.repos.d/* /usr/share/dnf5/repos.d/* /var/cache/dnf /var/cache/libdnf5
cat > /etc/yum.repos.d/lab.repo <<EOF
[lab]
name=lab
baseurl=file:///srv/repo
gpgcheck=0
EOF
dnf -y -q install lab-app-1.0 lab-lib-1.0
systemctl set-default multi-user.target
systemctl enable sshd
fi

# A local edit of a packaged file. Updates must keep it.
echo "# edited by the administrator" >> /etc/lab-app.conf

# First boot: host keys, so they are never part of an image, and the login
# details, which arrive as environment variables of the container.
cat > /usr/local/sbin/lab-access <<EOF
#!/bin/sh
set -eu
ssh-keygen -A
tr '\0' '\n' < /proc/1/environ > /run/lab-env
key=\$(sed -n 's/^LAB_PUBLIC_KEY=//p' /run/lab-env)
password=\$(sed -n 's/^LAB_SUDO_PASSWORD=//p' /run/lab-env)
[ -z "\$(sed -n 's/^LAB_BREAK_V2=//p' /run/lab-env)" ] || touch /etc/lab-app.reject-v2
rm /run/lab-env
user=root home=/root
if [ "$access" = sudo ]; then
  user=ops home=/home/ops
  if [ -n "\$password" ]; then
    echo "ops:\$password" | chpasswd
    echo 'ops ALL=(ALL) ALL' > /etc/sudoers.d/ops
  else
    echo 'ops ALL=(ALL) NOPASSWD: ALL' > /etc/sudoers.d/ops
  fi
fi
install -d -m 700 -o \$user -g \$user \$home/.ssh
echo "\$key" > \$home/.ssh/authorized_keys
chown \$user:\$user \$home/.ssh/authorized_keys
chmod 600 \$home/.ssh/authorized_keys
EOF
chmod 755 /usr/local/sbin/lab-access
cat > /etc/systemd/system/lab-access.service <<EOF
[Unit]
DefaultDependencies=no
After=local-fs.target
Before=sockets.target ssh.service ssh.socket sshd.service sshd-keygen.target
[Service]
Type=oneshot
RemainAfterExit=yes
ExecStart=/usr/local/sbin/lab-access
[Install]
WantedBy=sysinit.target
EOF
[ "$access" = root ] || useradd -m -s /bin/bash ops
systemctl enable lab-access lab-app
systemctl mask apt-daily.timer apt-daily-upgrade.timer dnf-makecache.timer
