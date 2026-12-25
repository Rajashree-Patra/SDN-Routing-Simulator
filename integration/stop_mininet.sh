#!/usr/bin/env bash
set -euo pipefail

# Safely clean up leftover Mininet namespaces, links, and OVS bridges.
# Requires root privileges (sudo).

echo "Cleaning up Mininet state..."
sudo /usr/bin/mn -c
echo "Mininet cleanup complete."
