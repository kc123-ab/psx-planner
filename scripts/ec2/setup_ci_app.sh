#!/bin/bash
# Install Jenkins, Docker, k3s (single-node Kubernetes), Python and the AWS CLI on ci-app.
#   sudo bash setup_ci_app.sh
# Ubuntu 24.04 LTS, t3.large. Steps follow the official install pages:
#   Jenkins: https://www.jenkins.io/doc/book/installing/linux/   k3s: https://docs.k3s.io/quick-start
set -euo pipefail

apt-get update -y
apt-get install -y fontconfig openjdk-21-jre python3 python3-venv python3-pip git rsync curl unzip

# Docker
curl -fsSL https://get.docker.com | sh

# Jenkins (LTS). The signing key changed in 2026; if this fails, copy the current
# key URL from the Jenkins page above.
mkdir -p /etc/apt/keyrings
wget -qO /etc/apt/keyrings/jenkins-keyring.asc https://pkg.jenkins.io/debian-stable/jenkins.io-2026.key
echo "deb [signed-by=/etc/apt/keyrings/jenkins-keyring.asc] https://pkg.jenkins.io/debian-stable binary/" > /etc/apt/sources.list.d/jenkins.list
apt-get update -y && apt-get install -y jenkins
usermod -aG docker jenkins

# k3s (includes Traefik ingress on port 80 and metrics-server)
curl -sfL https://get.k3s.io | sh -s - --write-kubeconfig-mode 644
mkdir -p /var/lib/jenkins/.kube
cp /etc/rancher/k3s/k3s.yaml /var/lib/jenkins/.kube/config
chown -R jenkins:jenkins /var/lib/jenkins/.kube

# AWS CLI v2 (for the S3 copy of raw data)
if ! command -v aws >/dev/null; then
  curl -fsSL https://awscli.amazonaws.com/awscli-exe-linux-x86_64.zip -o /tmp/awscli.zip
  unzip -q /tmp/awscli.zip -d /tmp && /tmp/aws/install
fi

# Python venv + state folders for the pipeline (Spark local mode also needs Java: installed above)
sudo -u jenkins python3 -m venv /var/lib/jenkins/psx-venv
mkdir -p /var/lib/psx/data/raw /var/lib/psx/models && chown -R jenkins:jenkins /var/lib/psx

systemctl restart jenkins
echo
echo "Jenkins initial admin password:"
cat /var/lib/jenkins/secrets/initialAdminPassword
echo "Open http://<Elastic IP>:8080 and paste it."
