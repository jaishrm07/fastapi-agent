# FastAPI Repository Chat Agent

Production-oriented multi-agent system for answering questions about a Python repository, built around MCP-style services and a FastAPI gateway.

## Architecture

The stack contains five MCP servers plus one external API gateway:

1. `orchestrator`
   Routes queries, pulls conversation context, invokes downstream agents, and synthesizes answers.
2. `indexer`
   Parses Python files with `ast`, extracts entities and relationships, and populates the graph.
3. `graph_query`
   Traverses the knowledge graph for entity lookup, dependencies, import chains, and constrained custom queries.
4. `code_analyst`
   Explains functions and classes, extracts snippets, compares entities, and detects implementation patterns.
5. `memory`
   Stores session history and cached responses.
6. `gateway`
   Exposes REST and WebSocket APIs for indexing, chat, streaming, health, and graph statistics.

The assignment text says “five MCP servers” but enumerates only four. This implementation makes `memory` a first-class fifth agent because conversation state is explicitly required elsewhere in the spec.

### Flow

```text
User
  |
  v
FastAPI Gateway
  |
  v
Orchestrator MCP Agent
  |----> Memory Agent
  |----> Indexer Agent
  |----> Graph Query Agent ----> Neo4j / In-memory Graph
  |----> Code Analyst Agent
  |
  v
Synthesized Response
```

## Key Design Choices

- MCP transport: implemented as a JSON-RPC style `/mcp` endpoint with `initialize`, `tools/list`, and `tools/call`.
- Graph backend: `InMemoryGraphStore` for tests and local in-process runs, `Neo4jGraphStore` for multi-container deployment.
- Code intelligence: deterministic AST analysis instead of an LLM dependency, so tests stay stable and the system runs offline once indexed.
- Memory: isolated behind its own MCP server so orchestration logic does not own session state directly.
- Configuration: centralized with Pydantic Settings and nested service-specific environment variables.

## Project Layout

```text
src/talent_assignment/
  agents/            MCP agent implementations
  analysis/          code analysis and pattern detection
  gateway/           external FastAPI API
  indexing/          AST parsing and repository indexing
  knowledge/         graph storage backends
  mcp/               protocol, server, client
  memory/            conversation memory backends
  shared/            config, logging, errors, models
tests/               unit and integration coverage
docker-compose.yml   multi-service deployment
```

## Local Development

### Install

```bash
python3 -m venv .venv
.venv/bin/pip install -e '.[dev]'
```

### Run Tests

```bash
.venv/bin/pytest --cov=talent_assignment --cov-report=term-missing
```

### Run Individual Services

Open separate terminals and run:

```bash
.venv/bin/python -m talent_assignment.service_runner memory
.venv/bin/python -m talent_assignment.service_runner indexer
.venv/bin/python -m talent_assignment.service_runner graph_query
.venv/bin/python -m talent_assignment.service_runner code_analyst
.venv/bin/python -m talent_assignment.service_runner orchestrator
.venv/bin/python -m talent_assignment.service_runner gateway
```

The default local configuration uses the in-memory graph backend. For a real multi-process shared graph, use Docker Compose with Neo4j.

## Docker Compose

1. Copy `.env.example` to `.env`.
2. Start the stack:

```bash
docker compose up --build
```

Services:

- Gateway: `http://localhost:8000`
- Neo4j Browser: `http://localhost:7474`
- Neo4j Bolt: `bolt://localhost:7687`

## API

### `POST /api/chat`

Send a chat request and receive a synthesized response.

Request:

```json
{
  "session_id": "demo-session",
  "message": "Explain app.main.create_app",
  "stream": false
}
```

### `POST /api/index`

Index a local repository path or clone/index a repository URL.

Examples:

```json
{
  "repository_path": "/data/fastapi"
}
```

```json
{
  "repository_url": "https://github.com/fastapi/fastapi.git",
  "destination_path": "/data/fastapi"
}
```

### `GET /api/index/status/{job_id}`

Returns progress and statistics for an indexing job.

### `GET /api/agents/health`

Aggregated gateway and agent health.

### `GET /api/graph/statistics`

Returns indexed node and relationship counts.

### `WebSocket /ws/chat`

Streams chunked responses followed by a final payload.

## Sample Queries

- `What is the FastAPI class?`
- `Show me the docstring for app.routing.list_users`
- `How does app.main.create_app work?`
- `Compare app.main.FastAPI and app.main.AppFactory`
- `What depends on app.main.create_app?`

## Testing

The test suite covers:

- AST parsing and entity extraction
- repository indexing and graph population
- graph query tools and constrained custom queries
- code analysis and heuristic pattern detection
- memory storage and cache retrieval
- orchestrator routing and synthesis
- gateway REST, streaming, WebSocket, health, and statistics endpoints
- service factory and runner wiring

Current coverage target result in this repo: `82%`.

## Known Limitations

- The in-memory graph backend supports only a constrained Cypher subset for safety and testability.
- Pattern detection is heuristic and intentionally deterministic; it is not a semantic LLM analysis layer.
- The memory service uses in-memory storage; a production deployment would replace it with Redis or a database-backed store.
- Neo4j support is implemented but not exercised in the local unit test suite.

## Future Improvements

### Next-Level Scalability Roadmap

1. Replace in-memory session storage with Redis or Postgres-backed memory so conversation state, caches, and routing decisions survive restarts and can be shared across multiple orchestrator replicas.
2. Move indexing and long-running analysis jobs onto a queue-driven worker layer using Celery, Dramatiq, or a similar async job system so the gateway and orchestrator stay responsive under heavy load.
3. Add a durable repository ingestion pipeline with webhook-triggered indexing, git diff based incremental updates, and per-repository job isolation so the system can handle many repos concurrently instead of one-off local indexing.
4. Introduce a real service-to-service transport boundary with retries, deadlines, circuit breakers, and idempotency keys so agent failures degrade cleanly instead of cascading across the stack.
5. Shard responsibility between online query agents and offline enrichment workers so expensive graph expansion, embedding generation, and pattern extraction happen ahead of time rather than during user-facing requests.
6. Expand the graph layer to support multi-tenant repository partitions, richer symbol resolution, precomputed dependency paths, and hot query indexes so graph traversal cost does not grow linearly with repository size.
7. Add semantic retrieval alongside AST and graph search by storing embeddings for code snippets, docstrings, and entity summaries in a vector store, then letting the orchestrator blend symbolic and semantic search results.
8. Upgrade the orchestrator into a policy-driven planner that can choose parallel fan-out, sequential tool chains, cached answers, or fallback templates based on latency budgets, confidence thresholds, and tenant-specific preferences.
9. Add streaming at the orchestration layer with partial agent result emission so users can see graph hits, code snippets, and synthesized summaries progressively instead of waiting for the full response to finish.
10. Introduce horizontal scaling and stateless deployment patterns for gateway and orchestrator services behind a load balancer, with shared backing stores for memory, graph metadata, and job coordination.
11. Add production observability with distributed tracing, per-agent latency histograms, graph query cost tracking, queue depth monitoring, and correlation-ID based request debugging across every service boundary.
12. Strengthen reliability with rate limiting, admission control, backpressure, repository size quotas, and model-free fallback responses so the platform remains stable during traffic spikes or partial outages.
13. Harden the system for enterprise use with tenant-aware auth, repository-level authorization, secret rotation, audit logging, sandboxed code access rules, and stricter controls around custom graph queries.
14. Add evaluation infrastructure for answer quality, tool-routing accuracy, indexing freshness, and regression detection so changes to the planner or graph schema can be validated continuously rather than manually spot-checked.
15. Move deployment toward Kubernetes or another orchestration platform with autoscaling workers, rolling updates, health-based restarts, and separate environments for development, staging, and production.
