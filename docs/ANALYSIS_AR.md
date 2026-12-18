# تحليل المشروعين وتقرير النسخة المتوسطة

## 1. أهم الفروقات (من الكود)
| المكوّن | الأصلي | المختصر | قرار المتوسطة |
|---|---|---|---|
| المستخدمون والملكية (Supabase JWT، owner_id) | موجود | غير موجود (student_id نصّي) | يبقى |
| Docling ومعالجة الملفات | pdf, docx, pptx, html, md, txt, xlsx, صور | تصدير Markdown لأنواع أقل | يبقى كما هو |
| Chunking | router + strategies + quality | تقطيع Markdown بسيط | يبقى، في ملف واحد |
| Embeddings (multilingual-e5-small, 384) وHybrid Search (pgvector + full-text + RRF) | موجود | موجود | يبقى |
| Reranker (اختياري، معطّل افتراضيًا) | موجود | غير موجود | يبقى |
| Relevance gate والاستشهادات | مفصّل | مبسّط | يبقى الأصلي |
| BKT | موجود | موجود | يبقى الأصلي |
| SM-2، المتطلبات السابقة، خريطة المراحل | موجود | غير موجود | يبقى |
| اختبار تحديد المستوى، خطة الدراسة، الدروس | موجود | غير موجود | يبقى |
| Worker وطابور المهام وفحص الأسئلة | موجود | توليد مباشر وفحص أبسط | يبقى |
| تقييم RAG | موجود | غير موجود | يبقى (حُذف chunk_stats فقط) |

## 2. ملاحظات صريحة قبل المناقشة
- **الـ Agent:** الأصلي لا يحتوي حلقة أدوات. StageTutor يجمع السياق بخطوات ثابتة (حالة الطالب + الاسترجاع + بوابة الأدلة) ثم يستدعي LLM مرة واحدة. المختصر هو الذي يحتوي حلقة حقيقية (`run_agent`: يخطط، يختار أداة، ويعيد صياغة البحث) بحدود AGENT_MAX_STEPS. لم أنقلها لأنها تغيّر السلوك وتضيف استدعاءات LLM وبطئًا.
- **n8n:** لم أجده في أي من الملفين.
- **Docling وRAG وBKT:** مطبّقة في الكود، لكن لم أختبرها مع خدمات حقيقية.

## 3. ما الذي تغيّر
- دمج ملفات Python في `backend/app`: من 81 إلى 41 ملفًا (دون `__init__.py`).
- الأسطر شبه ثابتة (10,209 إلى نحو 10,000): هذا دمج تنظيمي، وليس حذف وظائف.
- مسارات الـ API نفسها (32 عملية).
- حُذف `chunk_stats.py` واختباره (أداة إحصاء لا يستدعيها التطبيق).
- لم تتغيّر Flutter (مجلد `fronted`) ولا ملفات SQL.

### أين ذهبت الملفات
| الجديد | يضم |
|---|---|
| ai/llm.py | base, ollama_provider, factory |
| ai/agent.py | stage_tutor |
| ai/rag/parsing.py | كل الـ parsers والـ registry |
| ai/rag/chunking.py | quality, strategies, router |
| ai/rag/retrieval.py | relevance, store, reranker, retriever |
| ai/rag/answering.py | context, prompt, tutor |
| ai/rag/embeddings.py, ingestion.py, evaluation.py | حزمها السابقة |
| ai/content/course_builder.py | concept_extractor, concept_linker, processor |
| ai/content/checks.py | code_verifier, validators |
| learning/rules.py | bkt, sm2, difficulty, stages, decisions, graph, quiz |
| learning/placement_service.py | placement_prep, placement_service |
| repositories/plan_quiz_repo.py | learning_plan_repo, placement_repo, quiz_repo |
| schemas.py | api, placement, plans, stages |
| api/v1/account, courses, study, assessment | ملفات المسارات الـ 11 |

## 4. الفحص
- الأصلي: 224 ناجحًا و2 فاشلان لعدم تثبيت sentence-transformers.
- المتوسطة: 224 ناجحًا (مع بديل وهمي للـ embedder؛ اختبارا chunk_stats حُذفا).
- لم يُختبر: Supabase وOllama وDocling ونموذج الـ embeddings الحقيقي، ولا بناء Flutter.

## 5. تقليص إضافي ممكن (يحتاج قراركم)
- processing_metrics (267 سطرًا): قياسات أداء فقط.
- الإشعارات الفورية core/events: تحتاج تعديل Flutter إلى polling.
- محلل HTML الخاص: الاستغناء عنه يغيّر جودة استخراج HTML.
