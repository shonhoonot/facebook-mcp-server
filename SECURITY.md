# Security policy

## Access tokens

Page access tokens are read only from the environment by `EnvironmentTokenProvider`. They are never sent in a query string, returned by a tool, written to audit logs, or included in error messages. Do not paste tokens into MCP prompts, issue trackers, chat transcripts, or source files.

Use one environment variable per Page and reference its name in `FACEBOOK_PAGES_JSON`. A future `TokenProvider` implementation can retrieve the same Page token from Supabase Vault, KMS, or another encrypted secrets store without changing tools or the Graph adapter.

## Public writes and destructive actions

All public-write paths start with a draft. `facebook_approve` defaults to `dry_run=true`; `dry_run=false` is the explicit final human action. There are no direct delete tools: deletion can only be drafted and approved through the same explicit workflow. Comment hiding is approval-gated and auditable.

Review the target resource and content before approving. Never enable autonomous public replies without a separate, documented approval policy.

## Incident response

If a token is exposed, immediately revoke it in Meta, generate a replacement, update only the secret store, and review `.facebook-mcp/audit.jsonl` for affected actions.
