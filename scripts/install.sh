#!/bin/bash
set -euo pipefail

# Install remember on mac-mini + laptop
# Run from the project root: bash scripts/install.sh

REMOTE="mac-mini"
REMOTE_HOME="/Users/jacobmorgan"
INSTALL_DIR="$REMOTE_HOME/.config/opencode/remember"
PYTHON="$REMOTE_HOME/.config/opencode/.runtime/venvs/semantic-search/bin/python"

echo "==> Creating directories on mac-mini..."
ssh "$REMOTE" "mkdir -p $INSTALL_DIR/remember $REMOTE_HOME/.config/opencode/.runtime/logs"

echo "==> Copying source files..."
scp src/remember/*.py src/remember/schema.sql "$REMOTE:$INSTALL_DIR/remember/"

echo "==> Installing click dependency..."
ssh "$REMOTE" "$PYTHON -m pip install click 2>/dev/null || true"

echo "==> Creating wrapper scripts..."
ssh "$REMOTE" "
cat > $INSTALL_DIR/remember-cli <<EOF
#!$PYTHON
import sys, os
sys.path.insert(0, '$INSTALL_DIR')
from remember.cli import main
main()
EOF
chmod +x $INSTALL_DIR/remember-cli

cat > $INSTALL_DIR/remember-mcp <<EOF
#!$PYTHON
import sys, os
sys.path.insert(0, '$INSTALL_DIR')
from remember.mcp_server import main
main()
EOF
chmod +x $INSTALL_DIR/remember-mcp

cat > $INSTALL_DIR/remember-index <<EOF
#!$PYTHON
import sys, os
sys.path.insert(0, '$INSTALL_DIR')
from remember.indexer import main
main()
EOF
chmod +x $INSTALL_DIR/remember-index
"

echo "==> Installing launchd agents..."
# Indexer on mac-mini (every 5 min)
scp launchd/com.jacobmorgan.remember-index.plist "$REMOTE:$REMOTE_HOME/Library/LaunchAgents/"
ssh "$REMOTE" "launchctl unload $REMOTE_HOME/Library/LaunchAgents/com.jacobmorgan.remember-index.plist 2>/dev/null || true; launchctl load $REMOTE_HOME/Library/LaunchAgents/com.jacobmorgan.remember-index.plist"

# Sync on laptop (every 5 min)
chmod +x scripts/sync-sessions.sh
cp launchd/com.jaaaacob.remember-sync.plist ~/Library/LaunchAgents/
launchctl unload ~/Library/LaunchAgents/com.jaaaacob.remember-sync.plist 2>/dev/null || true
launchctl load ~/Library/LaunchAgents/com.jaaaacob.remember-sync.plist

echo "==> Running initial sync..."
bash scripts/sync-sessions.sh

echo ""
echo "==> Done! remember is installed."
echo ""
echo "Test: ssh mac-mini $INSTALL_DIR/remember-cli search 'your query'"
echo ""
echo "Add to Claude Code MCP config (.mcp.json):"
echo '  "remember": { "command": "ssh", "args": ["mac-mini", "'$INSTALL_DIR'/remember-mcp"] }'
