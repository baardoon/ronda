#!/bin/sh
# Runs once, while the image is built. See setup.sh.
set -eu
cp /srv/repo/lab.rsa.pub /etc/apk/keys/
echo "v3 /srv/repo" > /etc/apk/repositories
apk add --no-cache "lab-lib=1.0-r0" "lab-app=1.0-r0"
sed -i 's/^\(lab-[a-z]*\)=.*/\1/' /etc/apk/world   # or it would never be upgraded
echo "# edited by the administrator" >> /etc/lab-app.conf

cat > /etc/init.d/lab-access <<'EOF'
#!/sbin/openrc-run
depend() { before sshd; }
start() {
  ssh-keygen -A
  install -d -m 700 /root/.ssh
  tr '\0' '\n' < /proc/1/environ | sed -n 's/^LAB_PUBLIC_KEY=//p' > /root/.ssh/authorized_keys
  chmod 600 /root/.ssh/authorized_keys
}
EOF
chmod 755 /etc/init.d/lab-access
sed -i 's/^#\?rc_sys=.*/rc_sys="docker"/' /etc/rc.conf
sed -i '/getty/d' /etc/inittab
for service in lab-access sshd lab-app; do rc-update add "$service" default; done
