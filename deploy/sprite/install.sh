#!/usr/bin/env bash
# Install or update the agent on a Fly.io Sprite, from the last commit of this repo:
#
#     deploy/sprite/install.sh <sprite> [time zone, such as Europe/Rome]
#
# The agent's account must already be on the Sprite, in ~/.mask4ai/account.json: this script does not touch it.
# Every version goes into its own folder. If a conversation is going on, the version that started it finishes it.
set -euo pipefail

sprite=${1:?usage: deploy/sprite/install.sh <sprite> [time zone]}
zone=${2:-UTC} # it decides when «today» starts
cd "$(dirname "$0")/../.."
version=$(git rev-parse --short HEAD)
export MSYS_NO_PATHCONV=1 # Git Bash on Windows would rewrite the paths of the Sprite

echo "1/4 Copying version $version to $sprite"
git archive --format=tar HEAD agent demo tests requirements.txt | fly sprites exec -s "$sprite" --stdin -- sh -c "
    set -e
    mkdir -p ~/mask4ai-agent/$version
    tar xf - -C ~/mask4ai-agent/$version"

echo "2/4 Installing the libraries and running the tests there"
fly sprites exec -s "$sprite" --no-stdin -- sh -c "
    set -e
    cd ~/mask4ai-agent/$version
    [ -d ~/venv ] || python3 -m venv ~/venv
    ~/venv/bin/pip install --quiet --disable-pip-version-check -r requirements.txt
    ~/venv/bin/python -m unittest --failfast
    ln -sfn $version ~/mask4ai-agent/current"

echo "3/4 Opening the doorbell, the only public address that the agent needs"
# The Sprite sleeps. When somebody writes to the agent, a notification from CryptoChat4AI wakes it and rings here.
fly sprites exec -s "$sprite" --no-stdin -- sh -c "
    set -e
    sprite-env services create doorbell --http-port 8090 -- \
        sh -c 'cd ~/mask4ai-agent/current && exec ~/venv/bin/python -m agent.doorbell'
    sprite-env services restart doorbell" > /dev/null
fly sprites config update -s "$sprite" --public-service doorbell

echo "4/4 Checking the chat when the doorbell rings, and every 10 minutes in case a notification gets lost"
# While the agent is talking with its owner the command goes on, and that keeps the Sprite awake.
fly sprites automations create check-chat -s "$sprite" --cron '*/10 * * * *' --timeout 90m --after none \
    --exec -- sh -c "cd ~/mask4ai-agent/current && exec env TZ=$zone ~/venv/bin/python -m agent"
# The first check asks CryptoChat4AI for the notifications. If a conversation is going on, that can wait until it ends.
fly sprites automations run check-chat -s "$sprite" || true
