#!/bin/bash
# Sync Claude Code session files to mac-mini for indexing
# Run via launchd or manually: bash scripts/sync-sessions.sh
set -euo pipefail

REMOTE="mac-mini"
REMOTE_DIR="/Users/jacobmorgan/Mirror/claude-sessions/projects"

ssh "$REMOTE" "mkdir -p $REMOTE_DIR"

rsync -az --delete \
    --include='*/' \
    --include='*.jsonl' \
    --exclude='tool-results/' \
    --exclude='*' \
    "$HOME/.claude/projects/" \
    "$REMOTE:$REMOTE_DIR/"
