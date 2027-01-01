// PSX Investment Planner: the whole pipeline as Jenkins stages.
//
// Triggers
//   * Daily, trading days after market close (17:00 Pakistan time): stages 1-8 with new data. Off for now, see below.
//   * GitHub push (webhook): tests, then stages 3-8 on the data already ingested.
//
// One-time setup on the Jenkins machine is in docs/GUIDE.md (Phase 8). It expects:
//   * credentials  'dockerhub'  (Username with password: Docker Hub user + access token)
//                  'hadoop-ssh' (SSH Username with private key: ubuntu + your .pem)
//   * a Python venv at /var/lib/jenkins/psx-venv with requirements-pipeline.txt installed
//   * kubectl working for the jenkins user (k3s kubeconfig)

pipeline {
  agent any

  // The daily timer is off to save AWS cost: it needs all 4 machines on at 17:00 Pakistan time.
  // To turn it on, uncomment cron. While the Hadoop machines are stopped, pushes fail at the
  // Spark stage and the live page stays as it was; for a manual build, choose SPARK_MODE = local.
  triggers {
    // cron('''TZ=Asia/Karachi
    // H 17 * * 1-5''')
    githubPush()
  }

  parameters {
    choice(name: 'SPARK_MODE', choices: ['yarn', 'local'], description: 'yarn = Hadoop cluster on EC2, local = Spark on the Jenkins machine (Hadoop nodes stopped)')
    booleanParam(name: 'FORCE_INGEST', defaultValue: false, description: 'Run ingestion even on a code push / manual build')
    string(name: 'DROP_FEATURES', defaultValue: '', description: 'Gate experiment: e.g. vol_5,vol_20,vol_60 makes a worse model')
  }

  environment {
    IMAGE        = 'khuldoon1234/psx-planner'
    VENV         = '/var/lib/jenkins/psx-venv'
    STATE        = '/var/lib/psx'                 // survives between builds
    RAW          = '/var/lib/psx/data/raw'
    CURRENT      = '/var/lib/psx/models/current'  // the promoted model
    // HADOOP_MASTER (private IP of hadoop-master) and S3_BUCKET are set once in
    // Manage Jenkins > System > Global properties > Environment variables.
    APP_URL      = 'http://localhost'             // the app behind the k3s ingress
  }

  options {
    timestamps()
    disableConcurrentBuilds()
    buildDiscarder(logRotator(numToKeepStr: '30'))
  }

  stages {
    stage('Checkout + tests') {
      steps {
        checkout scm
        sh '''
          mkdir -p "$RAW" "$STATE/models" build data
          . "$VENV/bin/activate"
          pip install -q -r requirements-pipeline.txt
          python -m pytest -q
        '''
      }
    }

    stage('1. Ingestion') {
      when {
        anyOf {
          triggeredBy 'TimerTrigger'
          expression { params.FORCE_INGEST }
        }
      }
      steps {
        sh '''
          . "$VENV/bin/activate"
          if ls "$RAW"/ingest_date=2* >/dev/null 2>&1; then MODE=daily; else MODE=backfill; fi
          python -m ingestion.ingest --mode $MODE --out "$RAW"
          if [ -n "$S3_BUCKET" ]; then aws s3 sync "$RAW" "s3://$S3_BUCKET/raw" --only-show-errors; fi
        '''
      }
    }

    stage('2. Validation') {
      steps {
        sh '. "$VENV/bin/activate" && python -m ingestion.validate --raw "$RAW"'
      }
    }

    stage('3. Spark processing') {
      steps {
        script {
          if (params.SPARK_MODE == 'yarn') {
            sshagent(credentials: ['hadoop-ssh']) {
              sh '''
                SSH="ssh -o StrictHostKeyChecking=no ubuntu@$HADOOP_MASTER"
                tar czf build/code.tgz processing planner
                scp -o StrictHostKeyChecking=no build/code.tgz ubuntu@$HADOOP_MASTER:/tmp/code.tgz
                # sync raw batches to HDFS (only new folders are copied)
                rsync -a -e "ssh -o StrictHostKeyChecking=no" "$RAW/" ubuntu@$HADOOP_MASTER:/home/ubuntu/psx/raw/
                $SSH 'bash -lc "
                  set -e
                  mkdir -p ~/psx/code && tar xzf /tmp/code.tgz -C ~/psx/code
                  hdfs dfs -mkdir -p /psx/raw
                  hdfs dfs -put -f ~/psx/raw/* /psx/raw/
                  spark-submit --master yarn --deploy-mode client --num-executors 2 --executor-cores 2 --executor-memory 1g \
                    ~/psx/code/processing/features.py --raw hdfs:///psx/raw --out hdfs:///psx/features --stats ~/psx/features_stats.json
                  rm -rf ~/psx/features_out && hdfs dfs -get /psx/features ~/psx/features_out
                "'
                rm -rf data/features
                scp -r -o StrictHostKeyChecking=no ubuntu@$HADOOP_MASTER:/home/ubuntu/psx/features_out data/features
                scp -o StrictHostKeyChecking=no ubuntu@$HADOOP_MASTER:/home/ubuntu/psx/features_stats.json data/features_stats.json
              '''
            }
          } else {
            sh '. "$VENV/bin/activate" && python -m processing.features --raw "$RAW" --out data/features --stats data/features_stats.json'
          }
        }
      }
    }

    stage('4. Modeling') {
      steps {
        sh '''
          . "$VENV/bin/activate"
          python -m model.train --features data/features --out build/model --version "build-$BUILD_NUMBER" --drop-features "$DROP_FEATURES"
        '''
      }
    }

    stage('5. Gate') {
      steps {
        sh '''
          . "$VENV/bin/activate"
          python -m model.gate --new build/model --current "$CURRENT" --deployed-url "$APP_URL/model-info"
        '''
        script {
          def d = sh(returnStdout: true, script: '''python3 -c "import json;g=json.load(open('build/model/gate.json'));print('model', g['decision'], '(new MAE', g['new_mae'], ')')"''').trim()
          currentBuild.description = d
        }
      }
    }

    stage('6. Backtest') {
      steps {
        script {
          if (params.SPARK_MODE == 'yarn') {
            sshagent(credentials: ['hadoop-ssh']) {
              sh '''
                scp -o StrictHostKeyChecking=no "$CURRENT/index_monthly.json" ubuntu@$HADOOP_MASTER:/home/ubuntu/psx/index_monthly.json
                ssh -o StrictHostKeyChecking=no ubuntu@$HADOOP_MASTER 'bash -lc "
                  mkdir -p ~/psx/current && mv ~/psx/index_monthly.json ~/psx/current/
                  cd ~/psx/code && spark-submit --master yarn --deploy-mode client --num-executors 2 \
                    processing/backtest.py --model ~/psx/current --out ~/psx/backtest_summary.json
                "'
                scp -o StrictHostKeyChecking=no ubuntu@$HADOOP_MASTER:/home/ubuntu/psx/backtest_summary.json build/backtest_summary.json
              '''
            }
          } else {
            sh '. "$VENV/bin/activate" && python -m processing.backtest --model "$CURRENT" --out build/backtest_summary.json'
          }
        }
      }
    }

    stage('7. Build + push image') {
      steps {
        sh '. "$VENV/bin/activate" && python scripts/assemble_artifacts.py --model "$CURRENT" --raw "$RAW"'
        withCredentials([usernamePassword(credentialsId: 'dockerhub', usernameVariable: 'DOCKER_USER', passwordVariable: 'DOCKER_PASS')]) {
          sh '''
            echo "$DOCKER_PASS" | docker login -u "$DOCKER_USER" --password-stdin
            docker build -t $IMAGE:build-$BUILD_NUMBER -t $IMAGE:latest .
            docker push $IMAGE:build-$BUILD_NUMBER
            docker push $IMAGE:latest
            docker logout
          '''
        }
      }
    }

    stage('8. Deploy to Kubernetes') {
      steps {
        sh '''
          kubectl apply -f k8s/deployment.yaml -f k8s/service.yaml -f k8s/ingress.yaml
          kubectl set image deployment/psx-planner app=$IMAGE:build-$BUILD_NUMBER
          # if the new pods never become ready, go back to the previous version
          kubectl rollout status deployment/psx-planner --timeout=180s || { kubectl rollout undo deployment/psx-planner; exit 1; }
          kubectl get pods -l app=psx-planner -o wide
        '''
      }
    }
  }

  post {
    success { archiveArtifacts artifacts: 'build/model/metrics.json, build/model/gate.json, data/features_stats.json', allowEmptyArchive: true }
  }
}
