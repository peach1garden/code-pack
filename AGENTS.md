# Gitingest — Agent rules

Fork branch: `feat/repomix-integration` (Repomix advanced engine + simplified Chinese self-hosted UI).

## Dev commands

```bash
pip install -e ".[server,dev]"
npm install -g repomix   # only needed for advanced pack options
uvicorn server.main:app --reload --app-dir src
```

Health check: `http://127.0.0.1:8000/health`

## Architecture (do not confuse the two paths)

| Path | When | Engine |
| --- | --- | --- |
| **Native (default)** | `PackOptions.needs_repomix_engine()` is false | `ingestion.py` → `output_formatter.py` |
| **Advanced** | XML/Markdown/Plain, compress, comment stripping, etc. | `repomix_bridge.py` → `npx repomix` |

Clone, PAT, S3 cache, and rate limits always run in `query_processor.py` before the engine fork.

## Key files

| Area | Path |
| --- | --- |
| Engine fork | `src/server/query_processor.py` |
| Repomix CLI bridge | `src/gitingest/repomix_bridge.py` |
| Pack options | `src/gitingest/schemas/pack_options.py` |
| Default + Repomix ignore rules | `src/gitingest/utils/ignore_patterns.py`, `pattern_utils.py` |
| Chinese UI copy | `src/server/ui_strings_zh.py` (not inline in templates) |
| Form + advanced options UI | `src/server/templates/components/git_form.jinja`, `src/static/js/git_form.js` |
| Upload / repack APIs | `src/server/routers/ingest.py` |
| AI reader notice + digest assembly | `src/gitingest/output_formatter.py` (`format_ai_reader_notice`, `build_digest_content`, `finalize_pack_output`) |

Downloaded digests and API `summary` include a bilingual `[FOR AI READERS]` block at the top (all paths: native, Repomix advanced, local upload, CLI).

## Hard rules

- **Repomix `--ignore` globs** need a `**/` prefix for nested paths (e.g. `**/.vscode-ctags`, `**/*.out`). Native pathspec does not; use `format_ignore_patterns_for_repomix()` before calling Repomix.
- **`.gitignore` on web path**: after clone or upload, call `apply_gitignores_to_query()` (same as CLI `ingest_async` when `include_gitignored=False`).
- **UI strings**: add or change Chinese labels/tooltips in `ui_strings_zh.py`, reference via `{{ ui.key.label }}` in Jinja.
- **Windows + uvicorn**: Repomix runs via `asyncio.to_thread` + sync `subprocess.run` (not `create_subprocess_*`).
- **Do not commit** test log dumps (`pytest-full-out.txt`) or `.env`.

## Environment variables (common)

See `.env.example` and README § Self-host. Repomix: `REPOMIX_ENABLED`, `REPOMIX_COMMAND`, `REPOMIX_TIMEOUT_SEC`, `REPOMIX_FALLBACK_NATIVE`. Upload: `ZIP_MAX_UNCOMPRESSED_MB` (default 100), `ZIP_MAX_FILES` (default 10000).

## Deep docs

| Topic | File |
| --- | --- |
| Repomix integration, APIs, phases | `docs/repomix-integration.md` |
| Install, Docker, public API overview | `README.md` |
