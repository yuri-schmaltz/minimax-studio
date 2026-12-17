# Agent Access (MCP)

Agent Access lets an AI agent drive this Studio through the Model Context
Protocol. The agent starts a small local server, the server calls the same
HTTP API the browser uses, and nothing else changes: no extra port is
opened, no model is loaded, and the agent can only do what the Studio
already allows.

## Starting it

```bash
cd studio
python -m lib.mcp_server            # uses H3_STUDIO_URL or http://127.0.0.1:8787
```

Point an MCP client at that command. Example client entry:

```json
{
  "mcpServers": {
    "h3-studio": {
      "command": "python",
      "args": ["-m", "lib.mcp_server"],
      "cwd": "<path>/studio",
      "env": {"H3_STUDIO_URL": "http://127.0.0.1:8787"}
    }
  }
}
```

The Studio shows the command and the tool list under **Agent Access**
(bottom right), and `GET /api/agent-access/info` returns the same data.

No extra package is needed: the server is standard library only, so the
ComfyUI virtual environment stays untouched.

## Tools

| Tool | What it does |
|---|---|
| `h3_studio_status` | Studio, ComfyUI, GPU and queue state |
| `h3_autotune` | Recommended settings for this machine |
| `h3_generate` | Queue one render |
| `h3_list_jobs` | Queue and recent jobs |
| `h3_get_job` | One job: status, progress, clip URL |
| `h3_cancel_job` | Cancel a queued job or stop the running one |
| `h3_continue_job` | Continue a clip with a new prompt |
| `h3_list_gallery` | Finished clips |
| `h3_editor_projects` | Timeline projects |
| `h3_editor_export` | Export a project to MP4 |

A suggested order for an agent: `h3_studio_status`, then `h3_autotune` if
the user has not chosen settings, then `h3_generate`, then poll `h3_get_job`.

## Token for non-local access

By default the Studio answers only on `127.0.0.1` and no token exists. When the Studio is reachable from another machine — a shared port, a reverse proxy, Tailscale — set a token in the environment that starts the Studio:

```bash
H3_STUDIO_TOKEN=change-me python -m uvicorn server:app --host 0.0.0.0 --port 8787
```

With a token configured:

- a request from the loopback interface is served as before;
- any other request must send `Authorization: Bearer <token>`, or it gets `401`;
- `X-Forwarded-For` is honoured, so a proxy running on the same machine does not make a remote visitor look local;
- the page and its static files stay open, so a remote browser can load the interface; open `http://<host>:<port>/?token=<token>` once per tab and the interface attaches the token to its own API calls.

The MCP server reads the same variable and sends the header automatically:

```json
{
  "mcpServers": {
    "h3-studio": {
      "command": "python",
      "args": ["-m", "lib.mcp_server"],
      "cwd": "<path>/studio",
      "env": {"H3_STUDIO_URL": "http://192.168.1.20:8787", "H3_STUDIO_TOKEN": "change-me"}
    }
  }
}
```

`GET /api/agent-access/info` reports `token_required` so a client can tell which mode it is in. The token does not cover the `/ws/system` WebSocket.

## Behaviour

- **Arguments are validated before anything runs.** A bad value returns a
  JSON-RPC `-32602` error naming the argument; nothing is forwarded.
- **A Studio failure is a tool error, not a crash.** The result carries
  `isError: true` and the Studio's own message, so the agent can read it
  and choose another step.
- **Local only.** The server talks to `127.0.0.1` unless `H3_STUDIO_URL`
  says otherwise, and it exposes no tool that deletes media or projects.
- **Protocol**: JSON-RPC 2.0 over stdin/stdout, one message per line,
  protocol version `2024-11-05`. Supported methods: `initialize`, `ping`,
  `tools/list`, `tools/call`, plus the `notifications/initialized`
  notification.

## Limits

The agent needs the Studio to be running; the server does not start it.
Renders are still queued and executed by the Studio, so an agent cannot
run two renders at once or bypass the queue.
