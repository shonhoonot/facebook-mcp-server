# Facebook Operations MCP Server

Production-safe MCP integration for Facebook Page operations in a multi-tenant social-commerce platform. It supports multiple configured Pages, async Graph API calls, timeout/retry handling, an approval queue, dry runs, and append-only audit records.

It does **not** expose delete tools or send autonomous public replies.

## Phase-one tools

Read-only:

- `facebook_list_page_posts`
- `facebook_read_post_comments`
- `facebook_connection_health`

Approval-gated write tools:

- `facebook_draft_text_post`
- `facebook_draft_comment_reply`
- `facebook_draft_hide_comment`
- `facebook_draft_delete_post`
- `facebook_draft_delete_comment`
- `facebook_approve`

Every tool requires an `actor` for auditability. Draft tools create no public action. `facebook_approve` defaults to `dry_run=true`; only an explicit `dry_run=false` performs the approved Graph API request. Delete operations are deliberately available only as destructive drafts and still require the same approval workflow.

## Setup

```bash
uv sync --group dev
cp .env.example .env
```

Set a Graph API version supported by your Meta app. Configure Pages without placing tokens in JSON:

```dotenv
FACEBOOK_GRAPH_API_VERSION=v23.0
FACEBOOK_PAGES_JSON=[{"page_id":"123","token_env":"FACEBOOK_PAGE_TOKEN_MAIN","display_name":"Main shop"},{"page_id":"456","token_env":"FACEBOOK_PAGE_TOKEN_OUTLET","display_name":"Outlet"}]
FACEBOOK_PAGE_TOKEN_MAIN=...
FACEBOOK_PAGE_TOKEN_OUTLET=...
```

Start the server:

```bash
uv run facebook-mcp-server
```

The process validates every required environment variable at startup. Do not put tokens in prompts, command arguments, URLs, or source code.

## MCP client configuration

Replace `/absolute/path/facebook-mcp-server` with this repository's absolute path.

### Codex

```toml
[mcp_servers.facebook_operations]
command = "uv"
args = ["--directory", "/absolute/path/facebook-mcp-server", "run", "facebook-mcp-server"]
```

### Claude Code

```bash
claude mcp add facebook-operations -- uv --directory /absolute/path/facebook-mcp-server run facebook-mcp-server
```

### Claude Desktop

```json
{
  "mcpServers": {
    "facebook-operations": {
      "command": "uv",
      "args": ["--directory", "/absolute/path/facebook-mcp-server", "run", "facebook-mcp-server"]
    }
  }
}
```

### Cursor

Add this to Cursor MCP settings:

```json
{
  "mcpServers": {
    "facebook-operations": {
      "command": "uv",
      "args": ["--directory", "/absolute/path/facebook-mcp-server", "run", "facebook-mcp-server"]
    }
  }
}
```

## Testing

```bash
uv run ruff check .
uv run mypy src
uv run pytest
```

## Integration-test instructions

1. Create a Meta test app and a test Page; use only test data.
2. Put the test Page token in an environment variable referenced by `FACEBOOK_PAGES_JSON`.
3. Run `facebook_connection_health`, `facebook_list_page_posts`, and `facebook_read_post_comments` with a named test actor.
4. Create a draft post or reply, call `facebook_approve` with `dry_run=true`, and inspect the structured preview.
5. Only after human verification, use `dry_run=false` against the test Page and confirm the audit record contains the actor, tool, target, timestamp, and result.

Never run write integration tests against a production Page without an approved change window.
