#!/bin/bash
# Install Hadoop 3.3.6 + Spark 3.5.3 on an Ubuntu EC2 instance and start this node's daemons.
#
#   On hadoop-master:   sudo bash setup_hadoop_node.sh master <MASTER_PRIVATE_IP>
#   On each worker:     sudo bash setup_hadoop_node.sh worker <MASTER_PRIVATE_IP>
#
# Run it from inside the cloned repo (it copies hadoop/conf/*). Each node starts its own
# daemons with systemd, so the master does not need SSH access to the workers.
set -euo pipefail
ROLE=${1:?master or worker}
MASTER_IP=${2:?private IP of hadoop-master}
HADOOP_VERSION=3.3.6
SPARK_VERSION=3.5.3
REPO_DIR=$(cd "$(dirname "$0")/../.." && pwd)
USER_NAME=ubuntu

apt-get update -y
apt-get install -y openjdk-11-jre-headless python3 python3-pip curl rsync

if [ ! -d /opt/hadoop ]; then
  curl -fsSL https://archive.apache.org/dist/hadoop/common/hadoop-$HADOOP_VERSION/hadoop-$HADOOP_VERSION.tar.gz | tar xz -C /opt
  ln -s /opt/hadoop-$HADOOP_VERSION /opt/hadoop
fi
if [ ! -d /opt/spark ]; then
  curl -fsSL https://archive.apache.org/dist/spark/spark-$SPARK_VERSION/spark-$SPARK_VERSION-bin-hadoop3.tgz | tar xz -C /opt
  ln -s /opt/spark-$SPARK_VERSION-bin-hadoop3 /opt/spark
fi

JAVA_HOME=$(dirname "$(dirname "$(readlink -f "$(which java)")")")
cat > /etc/profile.d/hadoop.sh <<EOP
export JAVA_HOME=$JAVA_HOME
export HADOOP_HOME=/opt/hadoop
export SPARK_HOME=/opt/spark
export HADOOP_CONF_DIR=/opt/hadoop/etc/hadoop
export YARN_CONF_DIR=/opt/hadoop/etc/hadoop
export PYSPARK_PYTHON=python3
export PATH=/opt/hadoop/bin:/opt/hadoop/sbin:/opt/spark/bin:\$PATH
EOP
echo "export JAVA_HOME=$JAVA_HOME" >> /opt/hadoop/etc/hadoop/hadoop-env.sh

grep -q " hadoop-master$" /etc/hosts || echo "$MASTER_IP hadoop-master" >> /etc/hosts
cp "$REPO_DIR"/hadoop/conf/*.xml /opt/hadoop/etc/hadoop/
cp "$REPO_DIR"/hadoop/conf/spark-defaults.conf /opt/spark/conf/
sed -i "s/MASTER_HOST/hadoop-master/g" /opt/hadoop/etc/hadoop/core-site.xml /opt/hadoop/etc/hadoop/yarn-site.xml
mkdir -p /data && chown -R $USER_NAME:$USER_NAME /data /opt/hadoop-$HADOOP_VERSION /opt/spark-$SPARK_VERSION-bin-hadoop3

unit() {  # unit <name> <command>
  cat > /etc/systemd/system/$1.service <<EOU
[Unit]
Description=$1
After=network-online.target
[Service]
User=$USER_NAME
EnvironmentFile=-/etc/environment
Environment=JAVA_HOME=$JAVA_HOME HADOOP_CONF_DIR=/opt/hadoop/etc/hadoop
ExecStart=$2
Restart=on-failure
[Install]
WantedBy=multi-user.target
EOU
  systemctl daemon-reload && systemctl enable --now $1
}

if [ "$ROLE" = master ]; then
  [ -d /data/namenode/current ] || sudo -u $USER_NAME JAVA_HOME=$JAVA_HOME /opt/hadoop/bin/hdfs namenode -format -nonInteractive
  unit hdfs-namenode "/opt/hadoop/bin/hdfs namenode"
  unit yarn-resourcemanager "/opt/hadoop/bin/yarn resourcemanager"
else
  unit hdfs-datanode "/opt/hadoop/bin/hdfs datanode"
  unit yarn-nodemanager "/opt/hadoop/bin/yarn nodemanager"
fi
echo "Done: $ROLE node is up. On the master check with:  hdfs dfsadmin -report  and  yarn node -list"
