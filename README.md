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

- Persistent memory backend and agent response cache eviction.
- Richer graph schema for call targets, decorators, and cross-module symbol resolution.
- Stronger incremental indexing with filesystem watchers or git diff integration.
- Token-level streaming from the orchestrator instead of chunked text batching.
