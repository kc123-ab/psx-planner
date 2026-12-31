#!/bin/bash
# Usage: entrypoint.sh namenode|datanode|resourcemanager|nodemanager|client
set -e
MASTER_HOST=${MASTER_HOST:-namenode}
sed -i "s/MASTER_HOST/${MASTER_HOST}/g" $HADOOP_CONF_DIR/core-site.xml $HADOOP_CONF_DIR/yarn-site.xml
mkdir -p /data
case "$1" in
  namenode)
    [ -d /data/namenode/current ] || hdfs namenode -format -nonInteractive -force
    exec hdfs namenode ;;
  datanode)        exec hdfs datanode ;;
  resourcemanager) exec yarn resourcemanager ;;
  nodemanager)     exec yarn nodemanager ;;
  client)          exec sleep infinity ;;
  *)               exec "$@" ;;
esac
