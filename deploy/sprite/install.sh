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

echo "1/3 Copying version $version to $sprite"
git archive --format=tar HEAD agent demo tests requirements.txt | fly sprites exec -s "$sprite" --stdin -- sh -c "
    set -e
    mkdir -p ~/mask4ai-agent/$version
    tar xf - -C ~/mask4ai-agent/$version"

echo "2/3 Installing the libraries and running the tests there"
fly sprites exec -s "$sprite" --no-stdin -- sh -c "
    set -e
    cd ~/mask4ai-agent/$version
    [ -d ~/venv ] || python3 -m venv ~/venv
    ~/venv/bin/pip install --quiet --disable-pip-version-check -r requirements.txt
    ~/venv/bin/python -m unittest --failfast
    ln -sfn $version ~/mask4ai-agent/current"

echo "3/3 Checking the chat every 2 minutes"
# The Sprite sleeps between one check and the next. While the agent is talking with its owner the command goes on, and
# that keeps the Sprite awake; the other checks are skipped in the meantime.
fly sprites automations create check-chat -s "$sprite" --cron '*/2 * * * *' --timeout 90m --after sleep_if_woken \
    --exec -- sh -c "cd ~/mask4ai-agent/current && exec env TZ=$zone ~/venv/bin/python -m agent"
