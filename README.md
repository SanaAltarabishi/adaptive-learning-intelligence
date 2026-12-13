# Adaptive Learning Intelligence

Domain-agnostic RAG + adaptive learning backend (FastAPI, Supabase Postgres + pgvector, Ollama) and Flutter client.

Status: engineering scaffold with tested pure-logic modules (BKT, SM-2, graph, path, chunking, context, eval).
It is NOT production-ready until the checklist in docs/PRODUCTION_CHECKLIST.md is satisfied.

See docs/RUN.md for setup.

# what about the gema-3? and why we use it and is it better than what we've done?
# what we are doing here ? plain_parser
# in docling:  what about the annotationss in teh images ? the output is the markdown right?
# also what about the ollama if 200 so imidatly going to do something not waiting the full chunck
# also if we like to customize the stuffs
# what about the contextual ??
# to fix the problem with the vpn

# كرمال لما ما نلاقي الجواب :
## TODO — RAG Relevance & Abstention
- [ ] Implement a calibrated relevance gate after retrieval/reranking and before context assembly.
- [ ] Do not treat RRF scores as relevance probabilities.
- [ ] Preserve and evaluate Cross-Encoder scores when reranking is enabled.
- [ ] Define safe behavior when reranking is disabled or unavailable.
- [ ] Prevent the LLM from answering unsupported or out-of-course questions.
- [ ] Validate that generated claims and citations are supported by retrieved chunks.
- [ ] Build a labeled evaluation dataset containing answerable, partially answerable, and unanswerable questions.
- [ ] Evaluate retrieval quality, abstention accuracy, and citation accuracy.
- [ ] Calibrate thresholds using a separate validation set and verify on a held-out test set.

المشاكل التي اكتشفناها فعلياً
1. Retrieval Precision: يسترجع مصادر كثيرة غير مرتبطة بالسؤال.
2. Relevance Gate: لا يوجد فلتر موثوق كفاية لمنع السياق غير المرتبط من الوصول إلى Tutor.
3. Table Parsing: جدول Glossary تم استخراجه بشكل خاطئ.
4. Image Understanding: لم نثبت أن النظام يستطيع فهم الصور بصرياً.
5. Duplicate Content: بعض Captions تتكرر في أكثر من Chunk.