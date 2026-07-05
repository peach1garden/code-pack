# Gitingest + Repomix Integration

This document tracks the MVP-C plan to add Repomix-style advanced packing to Gitingest while keeping the native Python fast path as the default.

## Related repositories

| Project | Remote |
| --- | --- |
| Gitingest (this repo) | https://github.com/coderamp-labs/gitingest |
| Repomix (reference only) | https://github.com/yamadashy/repomix |

**Out of scope:** Cloudflare Turnstile, Repomix Vue/VitePress frontend, MCP server integration.

## Design principles

1. **Native first** — clone, PAT handling, S3 cache, and rate limiting stay on the existing `query_processor.py` → `ingestion.py` path.
2. **Repomix as optional engine** — Node/Repomix runs only when the user enables advanced pack options on an already-cloned directory.
3. **Keep Gitingest UI** — extend `git_form.jinja`, `result.jinja`, and existing JS; no Vue rewrite.
4. **Simplified Chinese UI** — labels and hover tooltips live in `src/server/ui_strings_zh.py` (Phase 2).
5. **Performance** — default ingest has zero Node overhead; S3 cache keys include pack options to avoid stale or mixed results.

## Architecture

```mermaid
flowchart TB
  subgraph frontend [Gitingest frontend]
    Form[git_form.jinja]
    Result[result.jinja]
  end

  subgraph backend [Gitingest backend]
    QP[query_processor.py]
    Clone[clone.py]
    S3[s3_utils.py]
  end

  subgraph fastPath [Fast path default]
    Ingest[ingestion.py]
    Fmt[output_formatter.py]
  end

  subgraph advPath [Advanced path optional]
    RP[repomix_bridge.py]
    Node[npx repomix on clone dir]
  end

  Form --> QP
  QP --> Clone
  Clone --> S3
  S3 -->|cache miss| Decision{Advanced options?}
  Decision -->|no| Ingest --> Fmt --> Result
  Decision -->|yes| RP --> Node --> Result
```

### Decision: when to use Repomix

Use native ingest when **all** of the following hold:

- `output_style == "digest"` (Gitingest default)
- No compress / remove-comments / remove-empty-lines / line-numbers / parsable flags
- No Repomix-only output formats (xml, markdown, plain via Repomix)

Otherwise route to `repomix_bridge.py` after clone (and after S3 cache miss).

Implement this as `needs_repomix_engine(pack_options)` in Phase 1.

## Environment

### Verified baseline (2026-07-05)

| Tool | Required | This machine |
| --- | --- | --- |
| Python | 3.10+ (project allows 3.8+) | 3.13.13 |
| pip editable install | `pip install -e ".[server,dev]"` | OK |
| Node.js | 22+ for advanced path | v24.16.0 |
| npm | for `npx repomix` | 11.13.0 |

### Install

```bash
git clone <your-fork-url>
cd gitingest
git checkout feat/repomix-integration
pip install -e ".[server,dev]"
npm install -g repomix   # optional; Docker image pre-installs it
```

### Run dev server

```bash
uvicorn server.main:app --reload --app-dir src
```

See `.env.example` for S3, Sentry, and metrics variables. Repomix-specific variables (Phase 1+):

| Variable | Default | Description |
| --- | --- | --- |
| `REPOMIX_ENABLED` | `true` | Set `false` to disable advanced engine entirely |
| `REPOMIX_COMMAND` | `npx repomix` | Override CLI invocation (e.g. global `repomix`) |
| `REPOMIX_TIMEOUT_SEC` | `300` | Subprocess timeout for large repos + compress |
| `REPOMIX_FALLBACK_NATIVE` | `false` | On Repomix failure, fall back to native ingest |
| `ZIP_MAX_UNCOMPRESSED_MB` | `100` | Max uncompressed size for uploaded ZIP (MB) |

### Git proxy (local dev)

If `git config http.proxy` points to a local proxy (e.g. `127.0.0.1:7897`) and clone fails, pass an empty proxy for clone subprocesses:

```python
subprocess.run(..., env={**os.environ, "GIT_CONFIG_COUNT": "1", ...})
# or: git -c http.proxy= clone ...
```

Document any clone wrapper changes in `clone.py` when implemented.

## Key files

### Modify

| File | Role |
| --- | --- |
| `src/server/query_processor.py` | Branch native vs Repomix after clone / cache miss |
| `src/server/models.py` | Extend `IngestRequest` / response models |
| `src/gitingest/schemas/ingestion.py` | Extend `IngestionQuery` with pack options |
| `src/server/s3_utils.py` | Hash pack options into S3 object key |
| `src/server/templates/components/git_form.jinja` | Advanced options UI, upload section |
| `src/server/templates/components/result.jinja` | Security alerts, top files, file list |
| `src/static/js/git_form.js` | Advanced options, upload selection, one-click reset |
| `src/gitingest/utils/pattern_utils.py` | `process_patterns`, `apply_gitignores_to_query`, `format_ignore_patterns_for_repomix` |
| `src/gitingest/utils/ignore_patterns.py` | Default ignore set (ctags/cscope artifacts, etc.) |

### Add (by phase)

| Phase | File |
| --- | --- |
| 1 | `src/gitingest/repomix_bridge.py` |
| 1 | `tests/test_repomix_bridge.py` |
| 2 | `src/server/ui_strings_zh.py` |
| 2 | `src/server/templates/components/_tooltip.jinja` |
| 3 | `POST /api/repack`, `POST /api/ingest/upload` |

### Repomix reference (read-only)

- `website/client/composables/usePackOptions.ts` — option field names
- `src/cli/actions/defaultAction.ts` — CLI flags
- `website/server/src/domains/pack/remoteRepo.ts` — post-clone pack flow
- `src/core/security/securityCheck.ts` — secret detection metadata

## Data model (Phase 1 target)

Extend `IngestRequest` and `IngestionQuery`:

```python
output_style: Literal["digest", "xml", "markdown", "plain"] = "digest"
compress: bool = False
remove_comments: bool = False
remove_empty_lines: bool = False
show_line_numbers: bool = False
output_parsable: bool = False
file_summary: bool = True
directory_structure: bool = True
include_patterns: str = ""   # allow simultaneous include + exclude
ignore_patterns: str = ""
```

Engine selection is **derived** at runtime via `PackOptions.needs_repomix_engine()` — there is no separate `engine` field on the request.

**Pattern merge policy:** keep Gitingest native behavior for the fast path. On the Repomix path, pass `--include` / `--ignore` separately; Repomix ignore globs must be expanded with `format_ignore_patterns_for_repomix()` (see below).

## S3 cache keys

Current key inputs (`generate_s3_file_path`): provider, owner, repo, branch, commit, subpath, include/ignore pattern hash.

**Phase 1:** extend the hash segment to include normalized pack options (style, compress, comment/line flags, etc.) so advanced and default digests never share an object.

## Implementation phases

| Phase | Scope | Status |
| --- | --- | --- |
| 0 | Branch, this doc, env check | Done |
| 1 | `repomix_bridge.py`, models, query_processor fork, S3 key, tests | Done |
| 2 | Chinese UI, tooltips, git_form/result | Done |
| 2b | `ui_strings_zh.py`, `_tooltip.jinja` | Done |
| 3 | Re-pack API, file picker, ZIP/folder upload | Done |
| 4 | Docker repomix, CLI parity, README | Done |

## Repomix capability map (MVP-C)

| Feature | Engine | Notes |
| --- | --- | --- |
| XML / Markdown / Plain output | Repomix | `--style` |
| Compress (Tree-sitter) | Repomix | `--compress` |
| Remove comments / empty lines / line numbers | Repomix | CLI flags |
| Secretlint security warnings | Repomix metadata | Show in `result.jinja` |
| Include + ignore together | Form + both engines | Replace single pattern_type toggle |
| File list + re-pack | Native metadata + new API | Phase 3 |
| Top files by token | Repomix metadata or tiktoken | Phase 2 result page |
| ZIP / folder upload | New route | Phase 3 |

## Performance expectations

| Scenario | Behavior |
| --- | --- |
| Default ingest, no advanced flags | 100% native Python; same as upstream |
| Pattern / max_file_size only | Native |
| XML, compress, security scan, etc. | Spawn Repomix once per cache miss |
| S3 cache hit | No clone, no Repomix |
| Large repo + compress | Slower; show `advanced_slow_hint` in UI |

## Ignore patterns (native vs Repomix)

Both engines receive the same processed ignore set from `process_patterns()` (defaults in `DEFAULT_IGNORE_PATTERNS` plus form input).

| Concern | Native (`ingestion.py`) | Repomix (`repomix_bridge.py`) |
| --- | --- | --- |
| Matching | gitwildmatch via pathspec | Repomix glob (stricter for nested paths) |
| Nested files | `.vscode-ctags` matches `subdir/.vscode-ctags` | Bare `.vscode-ctags` matches **root only** |
| Fix | — | `format_ignore_patterns_for_repomix()` adds `**/` variants before `--ignore` |

Default ignores now include C/C++ dev artifacts: `.vscode-ctags`, `cscope.out`, `cscope.files`, `/tags`, `*~`, etc. (`ignore_patterns.py`).

**Web + CLI:** after clone or upload, `apply_gitignores_to_query()` merges `.gitignore` / `.gitingestignore` into `query.ignore_patterns` (same as CLI when `include_gitignored=False`).

## Self-hosted UI (fork)

| Item | Location / behavior |
| --- | --- |
| Chinese copy | `src/server/ui_strings_zh.py` |
| Advanced options + reset | `git_form.jinja` → **一键重置** restores default pack options (`git_form.js`) |
| Local upload | ZIP or folder via `POST /api/ingest/upload`; selection chip with clear |
| Tailwind CDN | Loaded at end of `base.jinja` to avoid blank screen while CDN loads |
| Removed chrome | Footer links and navbar GitHub star counter (templates/scripts removed) |

Homepage example repos are hidden (`show_examples=false` in `index.jinja`).

## Windows notes

Repomix subprocess uses `asyncio.to_thread` + sync `subprocess.run` with `shell=True` for `npx.cmd`. Env vars `NO_COLOR`, `CI`, `TERM=dumb` reduce ANSI noise in security alert parsing (`file_metadata.py`).

## New chat handoff

```text
Gitingest + Repomix — read AGENTS.md and docs/repomix-integration.md
Branch: feat/repomix-integration (local commits ahead of upstream)
Latest: ignore-pattern fix for Repomix nested paths, Chinese UI polish, upload/repack APIs
```

## Security notes (merge checklist)

- Upload paths are validated against traversal, `..`, and Windows drive-letter paths (`upload_utils.py`).
- Result page renders file paths and security alerts with `textContent` / DOM nodes, not `innerHTML`.
- S3 metadata cache stores `files`, `top_files`, `security_alerts`, and `ingest_id` for re-pack UI.
- Repomix CLI runs without `--quiet` so security scan output is captured from stdout/stderr.

## License

Both projects are MIT. Repomix attribution is noted in README advanced-pack section.
