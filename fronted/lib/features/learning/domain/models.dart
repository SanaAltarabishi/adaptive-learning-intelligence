enum CourseStatus {
  empty,
  processing,
  ready,
  failed;

  static CourseStatus parse(String value) => switch (value) {
        'empty' => empty,
        'ready' => ready,
        'failed' => failed,
        _ => processing,
      };
}

enum StageStatus {
  locked,
  available,
  inProgress,
  mastered,
  preparing;

  static StageStatus parse(String value) => switch (value) {
        'available' => available,
        'in_progress' => inProgress,
        'mastered' => mastered,
        'preparing' => preparing,
        _ => locked,
      };
}

enum ContentStatus {
  pending,
  queued,
  generating,
  ready,
  failed;

  static ContentStatus parse(String? value) => switch (value) {
        'queued' => queued,
        'generating' => generating,
        'ready' => ready,
        'failed' => failed,
        _ => pending,
      };
}

enum QuizOutcome {
  keepGoing,
  passed,
  failed;

  static QuizOutcome parse(String value) => switch (value) {
        'passed' => passed,
        'failed' => failed,
        _ => keepGoing,
      };
}

class Course {
  const Course({
    required this.id,
    required this.title,
    required this.status,
    this.documents = 0,
  });

  final String id;
  final String title;
  final CourseStatus status;
  final int documents;

  bool get isReady => status == CourseStatus.ready;

  factory Course.fromJson(Map<String, dynamic> json) => Course(
        id: json['id'] as String,
        title: json['title'] as String,
        status: CourseStatus.parse(json['status'] as String? ?? ''),
        documents: (json['documents'] as num?)?.toInt() ?? 0,
      );
}

class CourseDocument {
  const CourseDocument({
    required this.id,
    required this.title,
    required this.fileName,
    required this.chunks,
  });

  final String id;
  final String title;
  final String? fileName;
  final int chunks;

  String get label => fileName ?? title;

  factory CourseDocument.fromJson(Map<String, dynamic> json) => CourseDocument(
        id: json['id'] as String,
        title: json['title'] as String? ?? '',
        fileName: json['source_uri'] as String?,
        chunks: (json['chunks'] as num?)?.toInt() ?? 0,
      );
}

// ---------------------------------------------------------------- placement test

enum PlacementState {
  unavailable,
  preparing,
  notStarted,
  active,
  done,
  skipped;

  static PlacementState parse(String? value) => switch (value) {
        'preparing' => preparing,
        'not_started' => notStarted,
        'active' => active,
        'done' => done,
        'skipped' => skipped,
        _ => unavailable,
      };
}

class PlacementStatus {
  const PlacementStatus({
    required this.state,
    this.sessionId,
    this.maxQuestions = 0,
  });

  final PlacementState state;
  final String? sessionId;
  final int maxQuestions;

  factory PlacementStatus.fromJson(Map<String, dynamic> json) =>
      PlacementStatus(
        state: PlacementState.parse(json['state'] as String?),
        sessionId: json['session_id'] as String?,
        maxQuestions: (json['max_questions'] as num?)?.toInt() ?? 0,
      );
}

class PlacementQuestion {
  const PlacementQuestion({
    required this.id,
    required this.stem,
    required this.options,
    this.concept = '',
  });

  final String id;
  final String stem;
  final List<String> options;
  final String concept;

  factory PlacementQuestion.fromJson(Map<String, dynamic> json) =>
      PlacementQuestion(
        id: json['id'] as String,
        stem: json['stem'] as String,
        options: (json['options'] as List).map((o) => o.toString()).toList(),
        concept: json['concept'] as String? ?? '',
      );
}

class PlacementConceptResult {
  const PlacementConceptResult({
    required this.conceptId,
    required this.name,
    required this.correct,
    required this.total,
    required this.score,
  });

  final String conceptId;
  final String name;
  final int correct;
  final int total;
  final double score;

  factory PlacementConceptResult.fromJson(Map<String, dynamic> json) =>
      PlacementConceptResult(
        conceptId: json['concept_id'] as String,
        name: json['name'] as String? ?? '',
        correct: (json['correct'] as num?)?.toInt() ?? 0,
        total: (json['total'] as num?)?.toInt() ?? 0,
        score: (json['score'] as num?)?.toDouble() ?? 0,
      );
}

class PlacementResult {
  const PlacementResult({
    required this.level,
    required this.correct,
    required this.total,
    this.concepts = const [],
  });

  final double level;
  final int correct;
  final int total;
  final List<PlacementConceptResult> concepts;

  factory PlacementResult.fromJson(Map<String, dynamic> json) =>
      PlacementResult(
        level: (json['level'] as num?)?.toDouble() ?? 0,
        correct: (json['correct'] as num?)?.toInt() ?? 0,
        total: (json['total'] as num?)?.toInt() ?? 0,
        concepts: [
          for (final c in (json['concepts'] as List? ?? const []))
            PlacementConceptResult.fromJson(c as Map<String, dynamic>),
        ],
      );
}

/// The complete, already prepared test (`GET /placement/{id}/test`).
class PlacementTest {
  const PlacementTest({required this.questions, this.result});

  final List<PlacementQuestion> questions;
  final PlacementResult? result;

  factory PlacementTest.fromJson(Map<String, dynamic> json) => PlacementTest(
        questions: [
          for (final q in (json['questions'] as List? ?? const []))
            PlacementQuestion.fromJson(q as Map<String, dynamic>),
        ],
        result: json['result'] is Map<String, dynamic>
            ? PlacementResult.fromJson(json['result'] as Map<String, dynamic>)
            : null,
      );
}

class StageItem {
  const StageItem({
    required this.conceptId,
    required this.name,
    required this.description,
    required this.status,
    required this.pKnown,
    required this.order,
    required this.dueReview,
    required this.contentStatus,
    this.level = 0,
    this.requires = const [],
  });

  final String conceptId;
  final String name;
  final String? description;
  final StageStatus status;
  final double pKnown;
  final int order;
  final bool dueReview;
  final ContentStatus contentStatus;
  final int level;
  final List<String> requires;

  bool get isLocked => status == StageStatus.locked;
  bool get isPreparing => status == StageStatus.preparing;
  bool get isMastered => status == StageStatus.mastered;
  bool get isPlayable =>
      status == StageStatus.available ||
      status == StageStatus.inProgress ||
      status == StageStatus.mastered;

  bool get isGenerating => isPreparing && contentStatus != ContentStatus.failed;
  bool get generationFailed =>
      isPreparing && contentStatus == ContentStatus.failed;

  int get masteryPercent => (pKnown.clamp(0.0, 1.0) * 100).round();

  StageItem withContentStatus(ContentStatus value) => StageItem(
        conceptId: conceptId,
        name: name,
        description: description,
        status: status,
        pKnown: pKnown,
        order: order,
        dueReview: dueReview,
        contentStatus: value,
        level: level,
        requires: requires,
      );

  factory StageItem.fromJson(Map<String, dynamic> json) => StageItem(
        conceptId: json['concept_id'] as String,
        name: json['name'] as String,
        description: json['description'] as String?,
        status: StageStatus.parse(json['status'] as String),
        pKnown: (json['p_known'] as num).toDouble(),
        order: json['order'] as int,
        dueReview: json['due_review'] as bool,
        contentStatus: ContentStatus.parse(json['content_status'] as String?),
        level: json['level'] as int? ?? 0,
        requires: (json['requires'] as List? ?? const []).cast<String>(),
      );
}

class StageMap {
  const StageMap({
    required this.courseStatus,
    required this.stages,
    required this.recommendedType,
    required this.recommendedConceptId,
    required this.masteredCount,
    required this.totalCount,
  });

  final String courseStatus;
  final List<StageItem> stages;
  final String recommendedType;
  final String? recommendedConceptId;
  final int masteredCount;
  final int totalCount;

  int get total => totalCount == 0 ? stages.length : totalCount;
  double get progress => total == 0 ? 0 : masteredCount / total;
  bool get isComplete => total > 0 && masteredCount >= total;
  bool get needsPolling => stages.any((stage) => stage.isGenerating);

  StageItem? get recommended {
    final id = recommendedConceptId;
    if (id == null) return null;
    for (final stage in stages) {
      if (stage.conceptId == id) return stage;
    }
    return null;
  }

  /// Same map with one stage shown as queued right away (instant feedback on "retry").
  StageMap withStageQueued(String conceptId) => StageMap(
        courseStatus: courseStatus,
        stages: [
          for (final s in stages)
            s.conceptId == conceptId
                ? s.withContentStatus(ContentStatus.queued)
                : s,
        ],
        recommendedType: recommendedType,
        recommendedConceptId: recommendedConceptId,
        masteredCount: masteredCount,
        totalCount: totalCount,
      );

  StageItem? byId(String conceptId) {
    for (final stage in stages) {
      if (stage.conceptId == conceptId) return stage;
    }
    return null;
  }

  factory StageMap.fromJson(Map<String, dynamic> json) {
    final recommended =
        json['recommended'] as Map<String, dynamic>? ?? const {};
    return StageMap(
      courseStatus: json['course_status'] as String,
      stages: (json['stages'] as List)
          .map((item) => StageItem.fromJson(item as Map<String, dynamic>))
          .toList(),
      recommendedType: recommended['type'] as String? ?? 'done',
      recommendedConceptId: recommended['concept_id'] as String?,
      masteredCount: json['mastered_count'] as int? ?? 0,
      totalCount: json['total_count'] as int? ?? 0,
    );
  }
}

class SourceRef {
  const SourceRef({
    required this.index,
    required this.headingPath,
    required this.page,
  });

  final int index;
  final List<String> headingPath;
  final int? page;

  factory SourceRef.fromJson(Map<String, dynamic> json) => SourceRef(
        index: json['index'] as int,
        headingPath: (json['heading_path'] as List).cast<String>(),
        page: json['page'] as int?,
      );
}

class StageLesson {
  const StageLesson({
    required this.conceptId,
    required this.title,
    required this.mode,
    required this.isPreparing,
    required this.content,
    required this.sources,
    this.quality = 'structured',
  });

  final String conceptId;
  final String title;
  final String mode;
  final bool isPreparing;

  /// "structured" = real lesson; "legacy" = old short text, being upgraded;
  /// "fallback" = only course material, a real lesson is being prepared.
  final String quality;
  bool get isUpgrading => !isPreparing && quality != 'structured';
  bool get isDraft => isPreparing || quality == 'fallback';
  final String content;
  final List<SourceRef> sources;

  factory StageLesson.fromJson(Map<String, dynamic> json) => StageLesson(
        conceptId: json['concept_id'] as String,
        title: json['title'] as String,
        mode: json['mode'] as String? ?? 'practice',
        isPreparing: json['status'] == 'preparing',
        quality: json['quality'] as String? ?? 'structured',
        content: json['content'] as String,
        sources: (json['sources'] as List? ?? const [])
            .map((s) => SourceRef.fromJson(s as Map<String, dynamic>))
            .toList(),
      );
}

class ChatMessage {
  const ChatMessage({
    required this.role,
    required this.content,
    this.sources = const [],
    this.isError = false,
    this.isStreaming = false,
  });

  const ChatMessage.user(String content) : this(role: 'user', content: content);

  const ChatMessage.error(String content)
      : this(role: 'assistant', content: content, isError: true);

  final String role;
  final String content;
  final List<SourceRef> sources;
  final bool isError;

  /// True while tokens are still arriving; the text is provisional until the final event.
  final bool isStreaming;

  bool get isUser => role == 'user';
}

/// Events of the streaming tutor endpoint (see backend `/stages/{id}/chat/stream`).
sealed class ChatStreamEvent {
  const ChatStreamEvent();
}

class ChatDelta extends ChatStreamEvent {
  const ChatDelta(this.text);
  final String text;
}

/// Authoritative final answer: it REPLACES the streamed text (citations sanitised, evidence
/// gate applied by the server).
class ChatDone extends ChatStreamEvent {
  const ChatDone(this.message);
  final ChatMessage message;
}

class ChatStreamError extends ChatStreamEvent {
  const ChatStreamError(this.message);
  final String message;
}

class QuizQuestion {
  const QuizQuestion({
    required this.id,
    required this.stem,
    required this.options,
  });

  final String id;
  final String stem;
  final List<String> options;

  factory QuizQuestion.fromJson(Map<String, dynamic> json) => QuizQuestion(
        id: json['id'] as String,
        stem: json['stem'] as String,
        options: (json['options'] as List).cast<String>(),
      );
}

class NextQuestion {
  const NextQuestion({required this.outcome, required this.question});

  final QuizOutcome outcome;
  final QuizQuestion? question;
}

class AnswerResult {
  const AnswerResult({
    required this.correct,
    required this.correctIndex,
    required this.explanation,
    required this.pBefore,
    required this.pKnown,
    required this.outcome,
    required this.stars,
    required this.attempts,
    required this.mastered,
  });

  final bool correct;
  final int correctIndex;
  final String? explanation;
  final double pBefore;
  final double pKnown;
  final QuizOutcome outcome;
  final int stars;
  final int attempts;
  final bool mastered;

  factory AnswerResult.fromJson(Map<String, dynamic> json) {
    final pKnown = (json['p_known'] as num).toDouble();
    return AnswerResult(
      correct: json['correct'] as bool,
      correctIndex: json['correct_index'] as int,
      explanation: json['explanation'] as String?,
      pBefore: (json['p_before'] as num?)?.toDouble() ?? pKnown,
      pKnown: pKnown,
      outcome: QuizOutcome.parse(json['outcome'] as String),
      stars: json['stars'] as int,
      attempts: json['attempts'] as int,
      mastered: json['mastered'] as bool,
    );
  }
}

class ConceptProgress {
  const ConceptProgress({
    required this.conceptId,
    required this.name,
    required this.pKnown,
    required this.attempts,
    required this.mastered,
  });

  final String conceptId;
  final String name;
  final double pKnown;
  final int attempts;
  final bool mastered;

  factory ConceptProgress.fromJson(Map<String, dynamic> json) =>
      ConceptProgress(
        conceptId: json['concept_id'] as String,
        name: json['name'] as String,
        pKnown: (json['p_known'] as num).toDouble(),
        attempts: (json['attempts'] as num).toInt(),
        mastered: json['mastered'] as bool? ?? false,
      );
}

class AttemptHistoryItem {
  const AttemptHistoryItem({
    required this.id,
    required this.conceptId,
    required this.conceptName,
    required this.difficulty,
    required this.selectedIndex,
    required this.correctIndex,
    required this.correct,
    required this.createdAt,
    this.pBefore,
    this.pAfter,
  });

  final String id;
  final String conceptId;
  final String conceptName;
  final double difficulty;
  final int selectedIndex;
  final int correctIndex;
  final bool correct;
  final double? pBefore;
  final double? pAfter;
  final DateTime createdAt;

  factory AttemptHistoryItem.fromJson(Map<String, dynamic> json) =>
      AttemptHistoryItem(
        id: json['id'] as String,
        conceptId: json['concept_id'] as String,
        conceptName: json['concept_name'] as String,
        difficulty: (json['difficulty'] as num).toDouble(),
        selectedIndex: (json['selected_index'] as num).toInt(),
        correctIndex: (json['correct_index'] as num).toInt(),
        correct: json['correct'] as bool,
        pBefore: (json['p_before'] as num?)?.toDouble(),
        pAfter: (json['p_after'] as num?)?.toDouble(),
        createdAt: DateTime.parse(json['created_at'] as String).toLocal(),
      );
}

class CourseProfile {
  const CourseProfile({
    required this.totalAttempts,
    required this.correctAttempts,
    required this.accuracy,
    required this.currentStreak,
    required this.masteredCount,
    required this.weakConcepts,
    required this.concepts,
    required this.history,
  });

  final int totalAttempts;
  final int correctAttempts;
  final double accuracy;
  final int currentStreak;
  final int masteredCount;
  final List<String> weakConcepts;
  final List<ConceptProgress> concepts;
  final List<AttemptHistoryItem> history;

  factory CourseProfile.fromJson(Map<String, dynamic> json) => CourseProfile(
        totalAttempts: (json['total_attempts'] as num).toInt(),
        correctAttempts: (json['correct_attempts'] as num).toInt(),
        accuracy: (json['accuracy'] as num).toDouble(),
        currentStreak: (json['current_streak'] as num).toInt(),
        masteredCount: (json['mastered_count'] as num).toInt(),
        weakConcepts:
            (json['weak_concepts'] as List? ?? const []).cast<String>(),
        concepts: (json['concepts'] as List? ?? const [])
            .map((e) => ConceptProgress.fromJson(e as Map<String, dynamic>))
            .toList(),
        history: (json['history'] as List? ?? const [])
            .map((e) => AttemptHistoryItem.fromJson(e as Map<String, dynamic>))
            .toList(),
      );
}
