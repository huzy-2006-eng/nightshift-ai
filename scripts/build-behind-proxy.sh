#!/usr/bin/env bash
# Builds the images when Docker must go through an HTTPS proxy with its own CA
# (for example a corporate network or a cloud dev box). Judges on a normal
# network just run `make up`, which builds without any of this.
#   usage: CA_FILE=/path/to/ca.crt scripts/build-behind-proxy.sh
set -euo pipefail
: "${CA_FILE:?set CA_FILE to the proxy CA bundle}"
args=(--network host --secret "id=ca,src=${CA_FILE}" --build-arg "HTTPS_PROXY=${HTTPS_PROXY:-}" --build-arg "https_proxy=${HTTPS_PROXY:-}")
docker build "${args[@]}" -t nightshift-sandbox:local ./sandbox
docker build "${args[@]}" -t nightshift-agent:local .
