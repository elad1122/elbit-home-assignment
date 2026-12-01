def repo      = 'https://github.com/elad1122/elbit-home-assignment.git'
def gitBranch = '*/main'

def jobs = [
    [name: '1-build-flask-app',   script: 'jenkins/Jenkinsfile.app',
     desc: 'Build the Flask app image (tagged with git SHA) and push it to Docker Hub'],
    [name: '2-build-nginx-proxy', script: 'jenkins/Jenkinsfile.nginx',
     desc: 'Build the modified Nginx reverse-proxy image (tagged with git SHA) and push it to Docker Hub'],
    [name: '3-run-and-verify',    script: 'jenkins/Jenkinsfile.run',
     desc: 'Run both containers, expose Nginx on localhost only, and verify with a request'],
]

jobs.each { j ->
    pipelineJob(j.name) {
        description(j.desc)

        if (j.name == '3-run-and-verify') {
            parameters {
                stringParam('IMAGE_TAG', '', 'Image tag (git short SHA). Empty = current commit')
                booleanParam('KEEP_RUNNING', false, 'Leave containers running after the test (for demo)')
            }
        }

        definition {
            cpsScm {
                scm {
                    git {
                        remote { url(repo) }
                        branch(gitBranch)
                    }
                }
                scriptPath(j.script)
                lightweight(true)
            }
        }
    }
}