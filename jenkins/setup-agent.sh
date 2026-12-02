#!/usr/bin/env bash
# Sets up a Jenkins build agent on the SAME machine as the controller, under its own
# Linux user, so no build runs on the controller and the controller has no Docker access.
#
# Prerequisite (Jenkins UI): node "docker-agent-1" exists, label "docker",
# remote root /home/jenkins-agent/agent, launch "by connecting it to the controller"
# with "Use WebSocket". Its page shows the agent secret.
#
# Usage (in WSL):   sudo ./jenkins/setup-agent.sh
# The script asks for the agent secret (input hidden) and stores it only in
# /home/jenkins-agent/.agent-secret (mode 600). It is never written to this repo.
set -euo pipefail

AGENT_USER="jenkins-agent"
AGENT_NAME="${AGENT_NAME:-docker-agent-1}"
JENKINS_URL="${JENKINS_URL:-http://localhost:8080/}"
AGENT_HOME="/home/${AGENT_USER}"
WORK_DIR="${AGENT_HOME}/agent"
SECRET_FILE="${AGENT_HOME}/.agent-secret"

if [[ $EUID -ne 0 ]]; then
  echo "Run with sudo: sudo $0" >&2
  exit 1
fi

echo "==> Packages"
apt-get install -y -qq openjdk-21-jre-headless git curl python3 >/dev/null

echo "==> User ${AGENT_USER} (Docker access lives here, not on the controller)"
id "$AGENT_USER" >/dev/null 2>&1 || useradd -m -s /bin/bash "$AGENT_USER"
usermod -aG docker "$AGENT_USER"
if id -nG jenkins | tr ' ' '\n' | grep -qx docker; then
  gpasswd -d jenkins docker
  systemctl restart jenkins
fi

echo "==> Agent secret"
if [[ ! -s "$SECRET_FILE" ]]; then
  read -rs -p "Paste the secret shown on ${JENKINS_URL}computer/${AGENT_NAME}/ : " secret; echo
  [[ "$secret" =~ ^[0-9a-f]{64}$ ]] || { echo "That does not look like an agent secret" >&2; exit 1; }
  install -m 600 -o "$AGENT_USER" -g "$AGENT_USER" /dev/null "$SECRET_FILE"
  printf '%s' "$secret" > "$SECRET_FILE"
  unset secret
fi

echo "==> agent.jar"
install -d -o "$AGENT_USER" -g "$AGENT_USER" "$WORK_DIR"
# Wait for the controller (it may be restarting after the group change)
for _ in $(seq 1 60); do
  curl -sf -o /dev/null "${JENKINS_URL}login" && break
  sleep 2
done
sudo -u "$AGENT_USER" curl -sf -o "${AGENT_HOME}/agent.jar" "${JENKINS_URL}jnlpJars/agent.jar"

echo "==> systemd service jenkins-agent"
cat > /etc/systemd/system/jenkins-agent.service <<EOF
[Unit]
Description=Jenkins build agent ${AGENT_NAME}
After=network-online.target jenkins.service docker.service

[Service]
User=${AGENT_USER}
WorkingDirectory=${AGENT_HOME}
ExecStart=/usr/bin/java -jar ${AGENT_HOME}/agent.jar -url ${JENKINS_URL} -webSocket -name ${AGENT_NAME} -secret @${SECRET_FILE} -workDir ${WORK_DIR}
Restart=always
RestartSec=10

[Install]
WantedBy=multi-user.target
EOF
systemctl daemon-reload
systemctl enable --now jenkins-agent
systemctl restart jenkins-agent

echo "==> Checks"
sleep 5
systemctl --no-pager --lines=5 status jenkins-agent || true
sudo -u "$AGENT_USER" docker version --format 'agent user Docker access: OK (server {{.Server.Version}})'
if sudo -u jenkins docker ps >/dev/null 2>&1; then
  echo "WARNING: the jenkins (controller) user still has Docker access"
else
  echo "controller user has no Docker access: OK"
fi
echo "Done. ${JENKINS_URL}computer/${AGENT_NAME}/ should show the agent as connected."
