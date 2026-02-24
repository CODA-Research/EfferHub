#!/bin/bash
# Script to get and filter bot service logs for debugging agents

# Colors for output
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
NC='\033[0m' # No Color

echo -e "${BLUE}=== Bot Service Agent Debug Logs ===${NC}\n"

# Check if running via systemd
if systemctl is-active --quiet bot-service 2>/dev/null; then
    echo -e "${GREEN}Service running via systemd, fetching logs...${NC}\n"
    journalctl -u bot-service -n 100 --no-pager | grep -E "(agent|Agent|llm|LLM|Generating reply|Processing)" | tail -50
    exit 0
fi

# Check if running in tmux
TMUX_SESSION=$(tmux list-sessions 2>/dev/null | grep -E "(bot|service|uvicorn)" | head -1 | cut -d: -f1)
if [ -n "$TMUX_SESSION" ]; then
    echo -e "${GREEN}Found tmux session: $TMUX_SESSION${NC}"
    echo -e "${YELLOW}To view logs: tmux attach -t $TMUX_SESSION${NC}\n"
fi

# Check for running uvicorn process
UVICORN_PID=$(ps aux | grep "uvicorn app.main:app" | grep -v grep | awk '{print $2}' | head -1)
if [ -n "$UVICORN_PID" ]; then
    echo -e "${GREEN}Found uvicorn process: PID $UVICORN_PID${NC}"
    echo -e "${YELLOW}Logs are going to stdout of this process${NC}\n"
    
    # Try to get recent logs from /proc if available
    if [ -d "/proc/$UVICORN_PID/fd" ]; then
        echo -e "${BLUE}Recent agent-related logs:${NC}\n"
        # This won't work for already-written logs, but shows the approach
        echo "Note: Logs are written to stdout. To capture them, redirect stdout when starting the service."
    fi
fi

# Check for log files
if [ -f "bot_service.log" ]; then
    echo -e "${GREEN}Found log file: bot_service.log${NC}\n"
    echo -e "${BLUE}Recent agent-related entries:${NC}\n"
    grep -E "(agent|Agent|llm|LLM|Generating reply|Processing)" bot_service.log | tail -50
elif [ -f "/var/log/bot_service.log" ]; then
    echo -e "${GREEN}Found log file: /var/log/bot_service.log${NC}\n"
    echo -e "${BLUE}Recent agent-related entries:${NC}\n"
    grep -E "(agent|Agent|llm|LLM|Generating reply|Processing)" /var/log/bot_service.log | tail -50
else
    echo -e "${YELLOW}No log file found. Logs are written to stdout.${NC}"
    echo -e "${YELLOW}To capture logs, restart the service with:${NC}"
    echo -e "  ${BLUE}cd bot_service && uvicorn app.main:app --reload --env-file .env --host 0.0.0.0 --port 8000 > ../bot_service.log 2>&1${NC}\n"
fi

echo -e "\n${BLUE}=== Filtering Options ===${NC}"
echo "To filter logs for specific bot:"
echo "  grep 'bot_id.*1' bot_service.log"
echo ""
echo "To filter logs for specific agent:"
echo "  grep 'agent.*1' bot_service.log"
echo ""
echo "To see only errors:"
echo "  grep '\"level\":\"ERROR\"' bot_service.log"
echo ""
echo "To see agent processing flow:"
echo "  grep -E '(Processing agent|Agent.*produced|Agent processing complete)' bot_service.log"








