# Backend Core Engineering Rules (Stack-Agnostic)

> Not tied to any language or framework. Distilled from proven platform-backend engineering practice. These are baseline constraints for all backend projects and for AI-generated code. When applying to a specific project, map each rule to the corresponding mechanism in that project's chosen stack.

## 1. Structure & Boundaries

1. Organize code by business domain, not by technical type or by page. Every domain keeps the same fixed skeleton: API layer / business layer / data layer / transfer objects. All modules look alike.
2. Cross-cutting capabilities (auth, logging, exceptions, config, third-party adapters) live in the framework layer only. Business code consumes them, never re-implements them. No duplicate utilities, exceptions, or response types inside business domains.
3. Keep the API layer thin: receive parameters, run basic validation, delegate to the business layer, return the unified response. Business rules, SQL, external calls, and transaction orchestration never enter the API layer.
4. One dedicated adapter per external system (client + config + data models). The business layer depends only on the adapter interface. Auth, timeouts, retries, and call logging converge in the adapter layer; protocol details never appear in business code.
5. Layer the transfer objects: request/input objects, persistence entities, response/view objects, and import/export objects are all separate. Never expose a database entity directly to the outside or use it as an export structure.

## 2. Data & State

6. Master data comes first. Every business record must attach to master data with stable codes (organizations, assets, personnel). Ownership fields are filled in at creation time, never derived ad hoc at query time.
7. Workflow-style business = main record + detail records + step records. Every state transition writes a step entry (operator, time, remarks, evidence). Never just update a status field — traceability is the delivery baseline for workflow business.
8. Enumerate all discrete values (status, type, source) with documented meanings; no magic values scattered in code. Define state-transition rules explicitly, not through scattered if-else branches.
9. Keep statistics separate from business tables. Maintain aggregates through dedicated statistics logic, synced explicitly after business changes. Do not pile redundant summary columns onto main tables.
10. Choose storage by data nature: transactional data, caches, continuous/document data, analytical data, and files each go to the appropriate store. Do not force everything into a single relational database.
11. All database access uses parameterized queries. Dynamic table/column names must go through an allowlist. Never concatenate user input into SQL.

## 3. Security & Permissions

12. Permissions have three mandatory layers: authentication (who you are), functional permission (what you may call), data permission (which data you may see/change). Menu- or endpoint-level checks never substitute for data-boundary checks.
13. Make data permissions explicit: narrow the visible scope by the current user before list queries (return empty results when unauthorized); re-verify ownership of the target data before save, delete, and export. Query-side narrowing and write-side verification are two independent lines of defense.
14. Anonymous endpoints, CORS origins, and external callback entry points must be registered centrally and be explicitly auditable. They are security-surface changes requiring separate review — never added casually alongside a feature.
15. Write operations carry by default: an audit log (operator, source, parameters, result, duration) plus duplicate-submit/idempotency protection. Public anonymous endpoints additionally get rate limiting.
16. Secrets, passwords, and external-platform credentials come from a config center or environment injection only. No plaintext in code or repository.

## 4. Error Handling & Delivery Quality

17. One unified response structure and error semantics system-wide. Business failures return short, user-facing messages; a global handler catches everything else. No layer swallows exceptions or leaks stack traces to the client.
18. File download/export failures return structured errors, never raw exceptions. Imports validate in layers (format → required fields → dictionary values → master-data existence → business rules) and report row-level errors.
19. Long-running, retryable, or periodic work goes through a task queue/scheduler (queryable status, failure alerts, compensation support), never a synchronous blocking endpoint.
20. Attachments use two-phase management: upload to temporary storage first, promote to formal storage after the business save succeeds. One global attachment structure (path, name, ownership, uploader, time).
21. Data pushed or recognized by external systems lands in a staging layer first and becomes formal business data only after human confirmation. External-system outages must never break the main business chain.
22. Templates, seed data, config inventories, and scheduled-job inventories are deliverables equal to code. A module is "done" when the business loop runs end to end — not when the endpoints exist.

## 5. Code Style & Comments

23. Prefer long, explicit names over abbreviations; class/method names state the business meaning directly. Use one consistent verb set for common actions system-wide (list, detail, save, delete, import, export) — no invented synonyms.
24. Comments are written in the team's working language (for this team: Chinese). Class comments state the business role in one line with author and date; field comments document value meanings; method comments describe the business action, not the implementation.
25. Inline comments are few and precise — only at business-rule turning points. Forbidden: line-by-line translation comments, section divider banners, reviewer-facing explanations ("fixed per request"), and ownerless, deadline-less TODOs.
26. New code must match the existing style: follow the established naming conventions, injection style, and utility-library choices even when personal preference differs. Consistency beats "more modern" idioms.

## 6. Restraint (High-Frequency AI & Newcomer Failure Modes)

27. Do not introduce frameworks, patterns, or abstraction layers the project has not adopted. Technology choices are team decisions, not side effects of a single commit.
28. Do not over-defend: no redundant null-guards on trusted internal calls, no unreachable branches, no catch-and-rethrow that adds nothing.
29. Do not over-abstract: extract shared code only after the same pattern appears three or more times. No generic base classes for single scenarios, no speculative "extension points."
30. Do not modify shared foundations (unified response, base request types, aspects/middleware, global config) for a single feature's needs. Foundation changes are proposed, reviewed, and shipped separately.
