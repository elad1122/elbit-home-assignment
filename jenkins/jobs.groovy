// Job DSL seed script: creates every job of the assignment from this repository.
def repo          = 'https://github.com/elad1122/elbit-home-assignment.git'
def gitBranch     = '*/main'
def dockerhubRepo = 'elad1122'   // the only place the Docker Hub user is set for Jenkins

def repoParam = [type: 'string', name: 'DOCKERHUB_REPO', value: dockerhubRepo,
                 desc: 'Docker Hub user/organization to push to / pull from']

// Every image job runs the same generic pipeline, with different parameters
def imageJob = { String name, String image, String context, String desc ->
    [name: name, script: 'jenkins/Jenkinsfile.build', desc: desc, params: [
        repoParam,
        [type: 'string', name: 'IMAGE_NAME',  value: image,   desc: 'Docker Hub repository name'],
        [type: 'string', name: 'CONTEXT_DIR', value: context, desc: 'Docker build context in this repo'],
        [type: 'string', name: 'VERSION',     value: '',      desc: 'Optional extra semver tag, e.g. 1.1.0 (the git SHA tag is always pushed)'],
        [type: 'string', name: 'COMMIT_SHA',  value: '',      desc: 'Commit to build (set by 0-ci-pipeline). Empty = HEAD of main'],
    ]]
}

def jobs = [
    [name: '0-ci-pipeline', script: 'jenkins/Jenkinsfile.ci', pollScm: 'H/5 * * * *',
     desc: 'Entry point (polls main): builds all images in parallel from one commit, then runs 3-run-and-verify with that tag',
     params: []],

    imageJob('1-build-flask-app', 'flask-app', 'app',
             'Lint, build, scan and push the Flask app image (tagged with the git SHA)'),
    imageJob('2-build-nginx-proxy', 'nginx-proxy', 'nginx',
             'Lint, build, scan and push the modified Nginx reverse-proxy image (tagged with the git SHA)'),

    [name: '3-run-and-verify', script: 'jenkins/Jenkinsfile.run',
     desc: 'Run both containers, expose Nginx on localhost only, and verify with a request',
     params: [
        repoParam,
        [type: 'string', name: 'IMAGE_TAG', value: '', desc: 'Tag of flask-app and nginx-proxy (git short SHA; both are built from the same commit)'],
        [type: 'bool',   name: 'KEEP_RUNNING', value: false, desc: 'Leave containers running after the test (for a demo)'],
     ]],

    imageJob('4-build-queue-producer', 'queue-producer', 'producer',
             'Lint, build, scan and push the K8s producer image (tagged with the git SHA)'),
    imageJob('5-build-queue-consumer', 'queue-consumer', 'consumer',
             'Lint, build, scan and push the K8s consumer image (tagged with the git SHA)'),
]

jobs.each { j ->
    pipelineJob(j.name) {
        description(j.desc)

        if (j.params) {
            parameters {
                j.params.each { p ->
                    if (p.type == 'bool') {
                        booleanParam(p.name, p.value, p.desc)
                    } else {
                        stringParam(p.name, p.value, p.desc)
                    }
                }
            }
        }

        if (j.pollScm) {
            properties {
                pipelineTriggers {
                    triggers {
                        pollSCM { scmpoll_spec(j.pollScm) }
                    }
                }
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
