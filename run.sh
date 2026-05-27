#!/bin/bash
# Lumos Learning – Ticketing Portal
# Run this script to start the portal.

set -e

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
cd "$SCRIPT_DIR"

echo ""
echo "╔══════════════════════════════════════════════╗"
echo "║   Lumos Learning – Ticketing Portal          ║"
echo "╚══════════════════════════════════════════════╝"
echo ""

# Install dependencies if needed
if ! python3 -c "import streamlit" 2>/dev/null; then
    echo "📦 Installing dependencies..."
    pip3 install -r requirements.txt --quiet
fi

echo "🚀 Starting portal at http://localhost:8501"
echo "   Press Ctrl+C to stop."
echo ""

# caffeinate prevents Mac from sleeping while the portal runs
caffeinate -i streamlit run app.py \
    --server.port 8501 \
    --server.headless false \
    --browser.gatherUsageStats false
