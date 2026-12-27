#!/usr/bin/env bash
# Open the demo page on the Sprite of an agent. Do it again after each update, or the page stays at the old version:
#
#     deploy/sprite/page.sh <sprite>
#
# Everybody can use the page without an account, on the seven emails of the demo. Claude has a limit for each day, which
# is in demo/page.py. To close the page: fly sprites config update -s <sprite> --url-auth sprite
set -euo pipefail

sprite=${1:?usage: deploy/sprite/page.sh <sprite>}
export MSYS_NO_PATHCONV=1 # Git Bash on Windows would rewrite the paths of the Sprite

echo "1/2 Starting the page"
fly sprites exec -s "$sprite" --no-stdin -- sh -c "
    set -e
    sprite-env services create http --http-port 8080 -- \
        sh -c 'cd ~/mask4ai-agent/current && exec ~/venv/bin/python -m demo.page 0.0.0.0'
    sprite-env services restart http" > /dev/null

echo "2/2 Opening it to everybody"
fly sprites config update -s "$sprite" --url-auth public
