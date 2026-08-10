<!-- BEGIN:nextjs-agent-rules -->

# This is NOT the Next.js you know

This version has breaking changes — APIs, conventions, and file structure may all differ from your training data. Read the relevant guide in `node_modules/next/dist/docs/` (resolved from this file's directory; in monorepos the `next` package may not be visible from the repo root) before writing any code. Heed deprecation notices.

This block is written and re-added by `next dev` — verify at `node_modules/next/dist/server/lib/generate-agent-files.js`. Removing it from a diff only re-creates the uncommitted change; committing it with your work keeps the tree clean.

<!-- END:nextjs-agent-rules -->

## Web surface

- Primary navigation: Today, Field, Farmers, Insights, Campaigns.
- Supporting routes: `/actions`, `/settings`, `/farms`, `/fields`.
- Keep Farms and Farmers distinct. Do not turn source activity into canonical
  work, a diagnosis, a compliance verdict, or a field-to-purchase conversion.
- Read data only through same-origin `/api/v1/*`; browser code never receives
  database or source credentials.

## Commands

Run from `apps/web`:

```bash
pnpm typecheck
pnpm test:unit
pnpm build
```

## References

- [Current product surface](../../docs/ffl/CURRENT-PRODUCT.md)
- [Operating architecture](../../docs/ffl/OPERATING-ARCHITECTURE.md)

## Commit attribution

- Preserve the configured git identity; do not add a synthetic co-author line
  unless the user asks for one.
