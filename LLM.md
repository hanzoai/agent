# Hanzo AI Agent SDK

## Overview
Python framework for building AI agents and multi-agent systems with orchestration, MCP tools, memory, and observability via Hanzo Cloud.

## Architecture
```
agent/
├── src/agents/            # Core agent SDK (multi-agent, routing, orchestration)
├── sdk/                   # Extended SDK packages
├── control-plane/         # Agent control plane
├── deployments/           # K8s deployment manifests
├── docs/                  # Documentation (MkDocs)
├── examples/              # Usage examples
├── tests/                 # Test suite
└── scripts/               # Dev/build scripts
```

## Tech Stack
- **Language**: Python 3.9+
- **Package**: `hanzo-agent` on PyPI (v0.0.4) — `hanzoai` is the API client from hanzoai/python-sdk
- **Dependencies**: openai, pydantic, griffe, requests
- **Optional extras**: `[web3]`, `[tee]`, `[marketplace]`, `[cli]`
- **Docs**: MkDocs
- **Build**: uv, Makefile

## Optional extras (docs/extras-*.md)
`pip install "hanzo-agent[tee|marketplace|zap|cli|web3|full]"`. Each of the first four has a page; the pages
state what the code does, run against the code, and list what is broken. Status on main:

| Extra | Module | Imports | Notes |
|---|---|---|---|
| `tee` | `agents.extensions.tee` | yes | mock executor only (`exec` in-process); `verify()` checks signature is non-empty; `create_attestation_verifier_tool()` raises; `cryptography` is not imported |
| `marketplace` | `agents.extensions.marketplace` | **no** | wrong relative import of `Web3Agent` (lives in `extensions/web3`), `__init__` exports an undefined `create_marketplace_tools`; in-memory book, `aiohttp`/`redis` unused |
| `zap` | `agents.zap` | yes | client for a ZAP gateway over length-prefixed JSON (not Cap'n Proto); `create_zap_tools()` returns tools on a closed connection; `list_resources()` raises `TypeError` |
| `cli` | `agents.extensions.cli` | **no** | imports the removed `hanzo_agents.core`; `click`/`rich` unused; no console script |

When one of these is fixed, delete its "Known gaps" lines in the page.

## Build & Run
```bash
uv sync --all-extras        # Install with all extras
uv run pytest               # Run tests
make dev                    # Development mode
make test                   # Run test suite
```

## Key Concepts
1. **Agents**: LLMs with instructions, tools, and memory
2. **Networks**: Multi-agent systems with semantic/rule-based/load-balanced routing
3. **Workflows**: Orchestrated multi-step processes (parallel, conditional, loop)
4. **State & Memory**: Shared state + vector search long-term memory
5. **Tools**: Enhanced tool system with MCP support
6. **Tracing**: Built-in observability via Hanzo Cloud

## Key Files
- `pyproject.toml` — Package config and dependencies
- `src/agents/` — Core agent implementation
- `docs/agents.md` — Agent documentation
- `docs/networks-and-orchestration.md` — Multi-agent docs
- `examples/` — Working examples

## Conversations (the Go package at the root)
The Go module `github.com/hanzoai/agent` (`agent.go`, `round.go`, `store.go`, `share.go`) is
the chat round and its history that cloud mounts at `/v1/agent/chat`. History is one SQLite
file per org; inside it a conversation belongs to the person who opened it (`User`, the
caller's validated subject), never to the org:

- list, read, record and the round see only the caller's own conversations; an id that is
  another member's, nobody's or absent reads 404 on GET, and a turn sent under it opens a
  fresh conversation of the caller's, so nothing says whether the id exists;
- rename, pin, archive, delete and share are the owner's alone;
- a caller that names no user is refused 403;
- a conversation recorded before users were kept (2026-09-07) names nobody and is nobody's:
  only a SuperAdmin (`Principal.Super`) reads one — `GET .../conversations?memberless=true`
  lists them (403 for anyone else) and GET by id opens one, each audited — and nobody
  writes, changes or shares it. The store logs each org's count of these the first time it
  opens the org.

`owns` and `reads` in `store.go` are the rule; every handler goes through them.

One org name, one file: `orgSlug` keeps a lowercase name as its own directory (every org IAM
holds) and gives any other name its lowercase form plus `~` and a SHA-256 prefix of its exact
bytes, so `Acme` and `acme` never share a store. Every read still compares `Org` exactly.

## Patterns
- OpenAI Chat Completions API compatible (works with 100+ providers via Hanzo Router)
- Pydantic models for configuration
- Async-first design
- MCP (Model Context Protocol) for tool integration

## How this ships

One way, and it runs on our own stack:

    push  ->  github.com/hanzoai/agent          (a mirror)
              .github/workflows/sync.yml         carries refs onward
      ->  git.hanzo.ai/hanzoai/agent             CANONICAL
              .hanzo/workflows/ci.yml            the checks
              .hanzo/workflows/deploy.yml        builds ghcr.io/hanzoai/agent

**git.hanzo.ai is canonical; GitHub is a mirror.** `.github/workflows/` holds
exactly one file, `sync.yml`, and its only job is getting refs to the forge.
Every build, check and deploy is a workflow under `.hanzo/workflows/`, which the
forge reads. `.hanzo/workflows` uses GitHub Actions syntax, so a workflow moves
between the two by changing directory and nothing else.

`deploy.yml` builds `Dockerfile.sdk` and tags `sdk-*`. It does **not** build
`control-plane`, which is what the workflow it replaces did: there is no
`control-plane/` directory on `main`. The orchestrator was hoisted into the root
Go module (tag `v0.1.1`, "drop control-plane/pkg nesting"), and the directory
survives only on the unmerged `consolidate/held-work` branch. Two things still
point at the old layout and are therefore stale, not load-bearing:
`deployments/docker/Dockerfile.control-plane` (COPYs from `control-plane/`) and
`Makefile.agents` (`cd control-plane && go build`).

A build never deploys itself. Nothing in `hanzoai/universe` references
`ghcr.io/hanzoai/agent`, so this image has **no consumer and no App CR**. That is
a real open question rather than an oversight: either a CR should exist, or the
image should stop being published. It is published today because it was
published yesterday, and because deleting the only producer of a live artifact is
how something goes stale with nothing red to show it.

### What is checked, and what is not

`ci.yml` gates the Go module (`gofmt`, `go build`, `go vet`, `go test` — all
pass) and the Python install the image depends on (`uv sync --frozen --no-dev`,
then `import agents`, matching `Dockerfile.sdk`'s `HEALTHCHECK`).

It deliberately does not run the Python lint/type/test suite, because none of it
passes on `main`:

| Command | State |
|---|---|
| `make sync` | **cannot resolve** — `requires-python` is `>=3.9`, a transitive `numpy` needs `>=3.10` |
| `make lint` (`ruff check`) | 2337 errors |
| `make tests` (`pytest`) | `INTERNALERROR` at collection; a test module `sys.exit(1)`s at import without `ANTHROPIC_API_KEY` |
| `make old_version_tests` | runs 3.9, the version `make sync` cannot resolve |

`tests.yml` ran `make sync` as the first step of all five of its jobs, so none of
them could have gone green. Fixing those four is real work with an owner; a
permanently red check is read as broken CI rather than as broken code, so the
debt is written down here instead.

### Deleted rather than migrated

- `test.yml` — a second copy of `tests.yml` with `|| true` on most steps, so it
  could not fail. Folded into one `ci.yml`.
- `docs.yml` — `make deploy-docs` is `mkdocs gh-deploy`, i.e. GitHub Pages. There
  is no `gh-pages` branch and `hanzoai.github.io/agent` 404s, so it never
  published anything. Pages is not how Hanzo serves sites.
- `publish.yml` — published this repo's dist to PyPI under the name
  `hanzoai/python-sdk` owns, so a release here could have published a downgrade
  over it. Removed in "fix(pypi): stop publishing this repo's dist as hanzoai",
  and not restored: publishing is `pypi: [.]` in `hanzo.yml`, which hanzoai/ci
  reads. The name comes from the pyproject, so the collision it was removed for
  cannot come back.
- `issues.yml` — upstream's stale-issue bot.

## Canonical Standards (HIP-1528)

- **Naming:** Plain CS/systems nouns only (`db`, `lease`, `id`, `idempotency`, `redact`, `geo`, `meter`, `drain`, `rpc`, `cluster`, `testutil`). Never invent poetic or thesaurus-Latin identifiers (`locus`, `tenure`, `mint`, `once`, `scrub`, `locate`, `supply`, `plane`, `coord`, `kit`, `seam`, `wire`, `forge`).
- **Endpoints & Transport:** First-party HTTP routes use `/v1/` only (including `/v1/machines`; never `/api/`). Native binary traffic runs over unified Pure-PQ mTLS 1.3 ZAP (`:9999`, `zap://<host>.zt` with no port numbers in config) and ZAP over UDS locally — zero legacy ports (`:9182`, `:2380`, `:9631`, `:19653`).
- **Stack & Coordination:** TypeScript (`.ts`/`.tsx`) with `bun`, Python with `uv`. Coordinate multi-agent work through `hanzo-mcp` (`memory`, `tracker`, `agent`, `think`, `research`).
- **Git Hosting:** Hanzo Factory (`git@git.zt` / `https://factory.hanzo.ai`) is canonical for pushes, PRs, issues, releases, and CI — never push to GitHub. Keep private org references and internal hostnames out of OSS repos.
- **Project Memory:** `LLM.md` is the only tracked memory file; `CLAUDE.md`, `AGENTS.md`, `GEMINI.md`, and `QWEN.md` are gitignored local symlinks to `LLM.md`.
