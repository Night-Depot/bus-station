"""Parts of the fake `claude` and `codex` that every managed fixture shares."""
import json
import sys

CATALOG = {
    "claude": {"type": "control_response", "response": {"subtype": "success", "request_id": "catalog", "response": {"models": [
        {"value": "haiku", "displayName": "Haiku"}, {"value": "sonnet", "displayName": "Sonnet"}, {"value": "opus", "displayName": "Opus"}]}}},
    "codex": {"data": [{"model": "gpt-fixture", "displayName": "GPT Fixture"}]},
}
OPERATOR = "Latest operator message (classify only this): "


def answer_catalog(provider, args, done=lambda: None):
    """Report the models and exit, when this run only asks for them."""
    if provider == "claude" and "--input-format" in args:
        json.loads(sys.stdin.readline())
        print(json.dumps(CATALOG["claude"]), flush=True)
    elif provider == "codex" and args[0] == "app-server":
        for line in sys.stdin:
            request = json.loads(line)
            if "id" in request:
                print(json.dumps({"id": request["id"], "result": CATALOG["codex"] if request["method"] == "model/list" else {}}), flush=True)
            if request["method"] == "model/list":
                break
    else:
        return
    done()
    sys.exit(0)


def operator_message(args):
    """The operator's words, when this run only classifies them."""
    prompt = args[-1]
    if OPERATOR not in prompt:
        return None
    assert "mcp_servers" not in " ".join(args[:-1]) and "bus_station" not in " ".join(args[:-1]), args
    if "--json-schema" in args:
        assert args[args.index("--mcp-config") + 1] == '{"mcpServers":{}}' and args[args.index("--tools") + 1] == "", args
    return json.loads(prompt.rsplit(OPERATOR, 1)[1])


def reply(provider, text, session="fixture", **extra):
    if provider == "codex":
        print(json.dumps({"type": "thread.started", "thread_id": session}))
        print(json.dumps({"type": "item.completed", "item": {"type": "agent_message", "text": text}}))
        print(json.dumps({"type": "turn.completed"}))
    elif sys.argv[sys.argv.index("--output-format") + 1] == "json":
        print(json.dumps({"is_error": False, "session_id": session, "result": text, **extra}))
    else:
        # Nobody confirmed that Claude prints events and also keeps to a schema.
        assert sys.argv[sys.argv.index("--output-format") + 1] == "stream-json" and "--verbose" in sys.argv and "--json-schema" not in sys.argv, sys.argv
        print(json.dumps({"type": "system", "subtype": "init", "session_id": session}))
        print(json.dumps({"type": "assistant", "session_id": session, "message": {"role": "assistant", "content": [{"type": "text", "text": text}]}}))
        print(json.dumps({"type": "result", "subtype": "success", "is_error": False, "session_id": session, "result": text, **extra}))
    sys.exit(0)


def decide(provider, **decision):
    """Claude puts the decision in its own field, Codex in its text."""
    if provider == "codex":
        reply(provider, json.dumps(decision))
    reply(provider, "", structured_output=decision)
