# Bot Service Logging Guide

## Accessing Logs

### Option 1: View logs in tmux session (Current Setup)
The service is running in a tmux session. To view logs:

```bash
tmux attach -t api_bots
```

Press `Ctrl+B` then `D` to detach without stopping the service.

### Option 2: Capture logs to a file
To capture logs to a file for later analysis, restart the service with output redirection:

```bash
cd ./bot_service
uvicorn app.main:app --reload --env-file .env --host 0.0.0.0 --port 8000 > ../bot_service.log 2>&1
```

Then view logs:
```bash
tail -f ../bot_service.log
```

### Option 3: Use the log capture script
The `capture_logs.py` script can filter and format agent-related logs:

```bash
# View all agent-related logs
./capture_logs.py < bot_service.log

# Filter for specific bot
./capture_logs.py --bot-id 1 < bot_service.log

# Filter for specific agent
./capture_logs.py --agent-id 5 < bot_service.log

# Show only errors
./capture_logs.py --level ERROR < bot_service.log

# Follow logs in real-time
tail -f bot_service.log | ./capture_logs.py --bot-id 1
```

## Log Format

Logs are in JSON format:
```json
{
  "time": "2026-01-25T18:00:00.123456+00:00",
  "level": "INFO",
  "logger": "app.ws_worker",
  "message": "Processing agent 1 (Trigger Detection, order 0, role Decision) - agent 1 of 4"
}
```

## Key Log Messages for Agent Debugging

### Agent Processing Flow
- `"Processing message for bot X with N agents"` - Message received, starting agent chain
- `"Processing agent X (Name, order Y, role Z)"` - Individual agent being processed
- `"Agent X produced output (N chars)"` - Agent successfully generated output
- `"Agent processing complete"` - All agents processed, ready to post

### LLM Calls
- `"Generating reply for agent X (Name) using model Y"` - LLM API call starting
- `"Empty response from Ollama for agent X"` - LLM returned empty response
- `"Failed to fetch response from Ollama"` - LLM API error

### Errors
- `"Bot X has no agents configured"` - Bot missing agents
- `"Agent X produced no output"` - Agent failed to generate response

## Filtering Examples

```bash
# All agent processing for bot 1
grep '"message".*"bot 1"' bot_service.log | grep -i agent

# All LLM calls
grep '"message".*"Generating reply"' bot_service.log

# All errors
grep '"level":"ERROR"' bot_service.log

# Agent chain flow for bot 1
grep -E '(Processing message for bot 1|Processing agent|Agent.*produced|Agent processing complete)' bot_service.log
```

## Enhanced Logging

The code now includes detailed logging for:
- Agent order and role information
- Accumulated outputs from previous agents
- RAG context retrieval
- LLM model and parameters used
- Agent output length and preview
- Complete agent processing summary

These logs help debug:
- Agent chain execution order
- Context passing between agents
- LLM API calls and responses
- Why agents might not be producing output








