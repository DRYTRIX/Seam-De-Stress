#!/bin/sh
# Platform schema first, then every tenant schema. Used as Render's
# preDeployCommand (a failure aborts the release instead of taking the
# running web service down) and by entrypoint.sh for self-run SaaS.
set -e
echo "Running platform migrations…"
flask upgrade-platform
echo "Running tenant migrations…"
flask tenants upgrade-all
