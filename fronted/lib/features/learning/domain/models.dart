enum CourseStatus {
  processing,
  ready,
  failed;

  static CourseStatus parse(String value) => switch (value) {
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
  const Course({required this.id, required this.title, required this.status});

  final String id;
  final String title;
  final CourseStatus status;

  bool get isReady => status == CourseStatus.ready;

  factory Course.fromJson(Map<String, dynamic> json) => Course(
        id: json['id'] as String,
        title: json['title'] as String,
        status: CourseStatus.parse(json['status'] as String? ?? ''),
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
  });

  final String conceptId;
  final String name;
  final String? description;
  final StageStatus status;
  final double pKnown;
  final int order;
  final bool dueReview;
  final ContentStatus contentStatus;

  bool get isLocked => status == StageStatus.locked;
  bool get isPreparing => status == StageStatus.preparing;
  bool get isMastered => status == StageStatus.mastered;
  bool get isPlayable =>
      status == StageStatus.available ||
      status == StageStatus.inProgress ||
      status == StageStatus.mastered;

  /// Waiting for the worker to write and verify this stage's questions.
  bool get isGenerating => isPreparing && contentStatus != ContentStatus.failed;
  bool get generationFailed =>
      isPreparing && contentStatus == ContentStatus.failed;

  int get masteryPercent => (pKnown.clamp(0.0, 1.0) * 100).round();

  factory StageItem.fromJson(Map<String, dynamic> json) => StageItem(
        conceptId: json['concept_id'] as String,
        name: json['name'] as String,
        description: json['description'] as String?,
        status: StageStatus.parse(json['status'] as String),
        pKnown: (json['p_known'] as num).toDouble(),
        order: json['order'] as int,
        dueReview: json['due_review'] as bool,
        contentStatus: ContentStatus.parse(json['content_status'] as String?),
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

  /// The API says "done" while the first stage is still being written, so completion
  /// is judged from the counts, never from `recommendedType` alone.
  bool get needsPolling => stages.any((stage) => stage.isGenerating);

  StageItem? get recommended {
    final id = recommendedConceptId;
    if (id == null) return null;
    for (final stage in stages) {
      if (stage.conceptId == id) return stage;
    }
    return null;
  }

  StageItem? byId(String conceptId) {
    for (final stage in stages) {
      if (stage.conceptId == conceptId) return stage;
    }
    return null;
  }

  factory StageMap.fromJson(Map<String, dynamic> json) {
    final recommended = json['recommended'] as Map<String, dynamic>? ?? const {};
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

class ChatMessage {
  const ChatMessage({
    required this.role,
    required this.content,
    this.sources = const [],
    this.isError = false,
  });

  const ChatMessage.user(String content)
      : this(role: 'user', content: content);

  const ChatMessage.error(String content)
      : this(role: 'assistant', content: content, isError: true);

  final String role;
  final String content;
  final List<SourceRef> sources;
  final bool isError;

  bool get isUser => role == 'user';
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
    required this.pKnown,
    required this.outcome,
    required this.stars,
    required this.attempts,
    required this.mastered,
  });

  final bool correct;
  final int correctIndex;
  final String? explanation;
  final double pKnown;
  final QuizOutcome outcome;
  final int stars;
  final int attempts;
  final bool mastered;

  factory AnswerResult.fromJson(Map<String, dynamic> json) => AnswerResult(
        correct: json['correct'] as bool,
        correctIndex: json['correct_index'] as int,
        explanation: json['explanation'] as String?,
        pKnown: (json['p_known'] as num).toDouble(),
        outcome: QuizOutcome.parse(json['outcome'] as String),
        stars: json['stars'] as int,
        attempts: json['attempts'] as int,
        mastered: json['mastered'] as bool,
      );
}
