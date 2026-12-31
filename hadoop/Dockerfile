# One image for every role of the LAPTOP Hadoop + Spark cluster (docker-compose.yml).
# Same Hadoop/Spark versions and config files as the EC2 cluster (scripts/ec2/setup_hadoop_node.sh).
FROM eclipse-temurin:11-jre-jammy

ARG HADOOP_VERSION=3.3.6
ARG SPARK_VERSION=3.5.3
RUN apt-get update && apt-get install -y --no-install-recommends python3 python3-pip curl procps \
    && rm -rf /var/lib/apt/lists/*
RUN curl -fsSL https://archive.apache.org/dist/hadoop/common/hadoop-${HADOOP_VERSION}/hadoop-${HADOOP_VERSION}.tar.gz \
      | tar xz -C /opt && ln -s /opt/hadoop-${HADOOP_VERSION} /opt/hadoop \
    && rm -rf /opt/hadoop/share/doc
RUN curl -fsSL https://archive.apache.org/dist/spark/spark-${SPARK_VERSION}/spark-${SPARK_VERSION}-bin-hadoop3.tgz \
      | tar xz -C /opt && ln -s /opt/spark-${SPARK_VERSION}-bin-hadoop3 /opt/spark

ENV HADOOP_HOME=/opt/hadoop SPARK_HOME=/opt/spark \
    HADOOP_CONF_DIR=/opt/hadoop/etc/hadoop YARN_CONF_DIR=/opt/hadoop/etc/hadoop \
    PYSPARK_PYTHON=python3 PATH=/opt/hadoop/bin:/opt/hadoop/sbin:/opt/spark/bin:$PATH

COPY conf/*.xml /opt/hadoop/etc/hadoop/
COPY conf/spark-defaults.conf /opt/spark/conf/
COPY entrypoint.sh /entrypoint.sh
RUN chmod +x /entrypoint.sh
ENTRYPOINT ["/entrypoint.sh"]
