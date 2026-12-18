#!/bin/bash
# Usage: ./deploy.sh "describe the change"
# Restarts every tracker that runs from this checkout: job-tracker and any job-tracker-<name>.
cd /home/goobytapag/job-tracker
.venv/bin/python -m unittest discover -s tests -q || { echo "Tests failed, not deploying."; exit 1; }
git add .
git commit -m "${1:-update}"
git push
units=$(systemctl list-unit-files --no-legend 'job-tracker*.service' | awk '{print $1}')
sudo systemctl restart ${units:-job-tracker}
echo "Deployed! Restarted: ${units:-job-tracker}"
