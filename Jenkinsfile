// NOTE — container engine is Podman on this VM, not Docker.
// Docker cannot execute containers here (runc setns + libnetwork are
// blocked: nested VM, no NET_ADMIN, no cgroup delegation). Podman +
// crun + --network host works. The Dockerfiles are unchanged and the
// images are Docker-format; on a normal machine `docker build` /
// `docker run` work as the README documents. `podman exec` does NOT
// work here (setns blocked), so seeding is done in the start command
// where needed, and the smoke test curls localhost from the agent.
pipeline {
    agent any

    environment {
        // Proxy for pip/curl on this VM (local forwarding proxy).
        HTTP_PROXY = 'http://127.0.0.1:8888'
        HTTPS_PROXY = 'http://127.0.0.1:8888'
        NO_PROXY = 'localhost,127.0.0.1'
        IMAGE = 'ambulance-dispatch:latest'
        CONTAINER = 'ambulance-smoke'
    }

    stages {
        stage('Checkout') {
            steps {
                // Local repo on this host (same machine the coordinator
                // initialised the git repo on). A remote Jenkins agent
                // would need the repo pushed to GitHub first.
                git url: 'file:///home/hatch/workspace/projects/ambulance-dispatch',
                    branch: 'main'
            }
        }

        stage('Test') {
            steps {
                sh 'python3 -m pip wheel --no-cache-dir -w vendor -r requirements.txt'
                // No qa_test.py exists for this app, so the check is a
                // syntax + import check. The pip install makes the
                // `import app` step meaningful on a bare agent.
                sh 'python3 -m pip install --break-system-packages -r requirements.txt'
                sh '{ python3 -m py_compile app.py && python3 -c "import app"; } 2>&1 | tee test.log'
            }
        }

        stage('Image Build') {
            steps {
                sh 'podman build --network host -t ambulance-dispatch:latest .'
            }
        }

        stage('Smoke Test') {
            steps {
                // Podman + --network host: the app answers on
                // http://localhost:5001/ and the smoke test is a plain
                // curl from the agent. No exec into the container.
                sh '''
                    podman rm -f ambulance-smoke || true
                    podman run -d --network host --name ambulance-smoke ambulance-dispatch:latest sh -c "python3 seed.py && exec gunicorn --bind 0.0.0.0:5001 --workers 1 app:app"
                    for i in $(seq 1 30); do
                        if curl -fs http://localhost:5001/ > /dev/null 2>&1; then
                            echo "UP after ${i}s"
                            break
                        fi
                        sleep 1
                    done
                    curl -f http://localhost:5001/ -o smoke.html || { echo "smoke test FAILED"; podman logs ambulance-smoke || true; exit 1; }
                    echo "Smoke test passed: HTTP 200 on /"
                '''
            }
        }

        stage('Archive') {
            steps {
                archiveArtifacts artifacts: 'test.log, smoke.html',
                                   allowEmptyArchive: true
            }
        }
    }

    post {
        always {
            // Never leave the smoke-test container behind, even on failure.
            sh 'podman rm -f ambulance-smoke || true'
        }
    }
}
