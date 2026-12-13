# LinkedIn & Naukri profile copy

## Headline
Product Engineer | AI Agent Harnesses | Backend & Distributed Systems | System Design (HLD/LLD) | Cloud, Security & Performance Optimization

## About
Product Engineer with hands-on experience in building AI agent workflows, scalable backend services, and cloud deployments. Focused on HLD/LLD, cost and performance optimization, security, networking, and reusable engineering abstractions. Experienced with Python, FastAPI, LangGraph, MCP, Redis, PostgreSQL, AWS and CI/CD; expanding systems engineering expertise through Rust and Kubernetes platform projects.

## Experience

### Tata Consultancy Services — Product Engineer
Nov 2025 - Present

- Built and deployed LangGraph/DeepAgents multi-agent workflows on AWS Bedrock AgentCore with task delegation and short-term conversational memory.
- Optimized infrastructure HLD, reducing infrastructure costs by approximately 30%.
- Optimized AI agent execution workflows, improving performance by 40%.
- Improved top-k retrieval accuracy from ~60% to 95%+ using MCP, BM25, semantic search, and two-stage reranking ending in ACE reranking.
- Improved medical-coding accuracy in the mapping tool by 60%.
- Achieved 80% task accuracy with ACE (Agentic Context Engineering), using Generator, Reflector, and Curator stages for domain adaptation.
- Cut ACE adaptation time from 24 to 5-6 hours through parallelism; reduced batch execution runtime by 75% (8 to 2 hours) through database/network concurrency and caching.
- Built a shared agent development library with reusable abstractions and components to standardize development across the team.
- Automated agent and MCP-server deployments with Jenkins CI/CD; built an AWS Lambda service to back up AgentCore conversational memory.
- Optimized Docker image size using Cython compilation and distroless runtime images, reducing runtime attack surface.

### Infigos Software Solutions Ltd — Backend Engineer
Jun 2025 - Nov 2025

- Contributed FastAPI services and multi-agent workflows for a US client, drafting government RFP responses from labor-rate data, competitor pricing, and historical project records.
- Integrated OpenAI/Anthropic APIs and Pinecone retrieval over past proposals; implemented Pydantic validation and service-layer architecture in a modular backend with a small engineering team.

### Infigos Software Solutions Ltd — Backend Engineer Intern
Dec 2024 - May 2025

- Designed asynchronous ML prediction workflows with FastAPI, Celery, and Redis; reduced model loading time by 60% with thread-safe processing and TTL-based model caching.
- Built banking case-management CRUD APIs with Node.js/Express, PostgreSQL, and Prisma; added Zod validation, Multer uploads, error handling, and health checks.
- Implemented concurrent pandas processing, MongoDB result storage, and Redis session management.
- Built TypeScript services and a custom Figma plugin to sync design tokens into a dashboard; reduced component payload size with compact schemas and connected GitHub-triggered CI/CD.

### LiveSitter — Software Developer Intern
Feb 2024 - Jun 2024

- Processed RTSP feeds from 500+ CCTV cameras using Python/Flask and Redis Pub/Sub.
- Built a Redis microservice for batch YOLO inference, reducing GPU costs by 40%; deployed on AWS EC2 with CI/CD.
- Added human-in-the-loop post-inference monitoring, reducing error rates by 30% in one month.

## Personal projects

### Distributed File Storage System - Rust
Planned

- Design a distributed file storage system in Rust with Tokio-based asynchronous TCP transport, peer discovery, message framing, and content-addressable storage.
- Design bounded-memory streaming, backpressure, hash-based deduplication, replication and authenticated transport to optimize throughput, storage costs and resource utilization.
- Benchmark maximum concurrent clients at a fixed latency/error-rate target, throughput, peak memory and cost per GiB against a comparable baseline; report measured improvements only.

### AI Agent Harness - Multi-Agent Orchestration
Design in progress

- Design a modular agent harness with project/task-level orchestration, dynamic subagent delegation, persistent memory, context construction/compaction, and deferred MCP tool loading.
- Design checkpointing, per-project execution locks, task queues and idempotent recovery, with isolated browser and tool sessions, artifact versioning and rollback.
- Plan execution-level observability for token usage, tool calls, latency, errors and cost; enforce sandboxing and permission-aware tool execution.

### Kubernetes GitOps & Secure Platform Engineering
Planned

- Design multi-AZ Kubernetes infrastructure with Terraform, stateless replicas, topology spread, autoscaling, load balancing and health checks.
- Plan CI-only image builds, tests and scans with GitHub Actions/Jenkins; update Git manifests and deploy exclusively through Argo CD reconciliation to Kubernetes, with Git-based rollback and drift detection.
- Plan Prometheus, Grafana, Loki and Alertmanager for metrics, logs and alerting; use RBAC, Pod Security Standards, default-deny NetworkPolicies, TLS and Vault or External Secrets Operator for secret management.
- Validate node/AZ failure recovery, rollout behavior, resource utilization and cost under load; verify unauthorized traffic and deployment access are blocked.

### Public Store Trend Tracker
Design in progress

- Design a YAML-configured public-store monitoring job using PostgreSQL with a tracked-account registry and change-event log; separate scheduling from execution with a 15-minute CronJob.
- Design canonical snapshots and cryptographic hashes to persist only changes in post metadata and permitted aggregate follower/following counts, retaining run timestamps and handling removed posts only after successful complete fetches.
- Plan idempotent writes, bounded retries, rate-limit handling and failure-aware reconciliation; use permitted API access and avoid collecting unnecessary personal data.

### MT5 - Algorithmic Trading & Backtesting Platform
Jul 2026 - Present

- Built a FastAPI/React platform for backtesting and live trading 25+ strategies on MetaTrader 5 XAUUSD data, with dependency injection and WebSocket-streamed signals.
- Separated signal generation from exit simulation and parallelized parameter sweeps with ProcessPoolExecutor.
- Added walk-forward validation, Monte Carlo risk-of-ruin analysis, broker-position reconciliation, a kill switch, trailing stops, and Telegram alerts.

### Zerodha MCP
Jul 2025 - Aug 2025

- Built an MCP server/client integration exposing Zerodha APIs to LLM tools for natural-language stock/options orders and multi-leg strategies, including straddles and strangles.

### Repel
Jul 2025 - Aug 2025

- Built a Gemini-powered website generation app with Monaco Editor and in-browser code execution using WebContainers.

### Draw
May 2025 - Jul 2025

- Built collaborative drawing with Pub/Sub messaging and WebSockets for bidirectional real-time updates across clients and sessions.

### One-Shot Learning - FaceNet
Jan 2024 - May 2024

- Implemented Inception layers, point-wise convolutions, and triplet loss to generate face embeddings, minimizing intra-class distance and maximizing inter-class separation.

## Naukri search focus
AI Engineer, Applied AI Engineer, Agent Engineer, Agent Harness Engineer, Software Engineer, Backend Engineer, Python Developer, Distributed Systems Engineer, DevOps Engineer, Platform Engineer, Cloud Engineer.

Search using engineering skills rather than industry-specific terminology. Exclude data science, data analysis, frontend and inference engine development roles.

## Before publishing
Keep planned projects labeled as planned until implementation and testing are complete. Verify the 30%, 40% and 60% metrics and container size change with actual evidence. Confirm Repel dates before posting.
