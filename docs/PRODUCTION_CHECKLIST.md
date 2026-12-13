# Not production-ready until all are done

- [ ] Integration tests against a real Postgres (testcontainers or a Supabase branch)
- [ ] Docling parsing validated on real PDFs/DOCX/PPTX (scanned + equations)
- [ ] Retrieval quality measured on a labeled eval set (hit@k, MRR); embedding/reranker chosen from results
- [ ] BKT parameters fitted on real student data (defaults are placeholders)
- [ ] Permanent LLM hosting decided (Colab and a local PC are not hosting)
- [ ] Rate limiting, request size limits, abuse protection
- [ ] Ingestion moved to a background queue if documents are large
- [ ] Structured logs/metrics/alerts (e.g. Prometheus/Sentry), backups, secret rotation
- [ ] Pin dependencies (requirements.lock.txt) and add CI (ruff, mypy, pytest)
- [ ] Review Supabase RLS decisions and free-tier limits
- [ ] Human review workflow for generated questions (drafts -> approved)
