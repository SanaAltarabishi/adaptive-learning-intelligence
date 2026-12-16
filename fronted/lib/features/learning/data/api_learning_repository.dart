import '../../../core/networking/api_client.dart';
import '../domain/models.dart';

class ApiLearningRepository {
  const ApiLearningRepository(this._api);

  final ApiClient _api;

  static String _id(String value) => Uri.encodeComponent(value);

  Future<List<Course>> courses() async {
    final json = await _api.get('/courses') as List;
    return json
        .map((item) => Course.fromJson(item as Map<String, dynamic>))
        .toList();
  }

  Future<StageMap> stageMap(String courseId) async => StageMap.fromJson(
        await _api.get('/courses/${_id(courseId)}/stages') as Map<String, dynamic>,
      );

  Future<void> retryStage(String conceptId) async {
    await _api.post('/stages/${_id(conceptId)}/retry');
  }

  Future<StageLesson> stageLesson(String conceptId) async => StageLesson.fromJson(
        await _api.get('/stages/${_id(conceptId)}/lesson') as Map<String, dynamic>,
      );

  Future<CourseProfile> courseProfile(String courseId) async =>
      CourseProfile.fromJson(
        await _api.get('/courses/${_id(courseId)}/profile') as Map<String, dynamic>,
      );

  Map<String, dynamic> _chatBody(
    String message,
    List<ChatMessage> history, {
    String? activeQuestionId,
    String? lastQuestionId,
    int? lastSelectedIndex,
  }) =>
      {
        'message': message,
        'history': [
          for (final turn in history.where((m) => !m.isError && !m.isStreaming))
            {'role': turn.role, 'content': turn.content},
        ],
        if (activeQuestionId != null) 'active_question_id': activeQuestionId,
        if (lastQuestionId != null) 'last_question_id': lastQuestionId,
        if (lastSelectedIndex != null) 'last_selected_index': lastSelectedIndex,
      };

  static ChatMessage _assistant(Map<String, dynamic> json) => ChatMessage(
        role: 'assistant',
        content: json['answer'] as String,
        sources: (json['sources'] as List? ?? const [])
            .map((source) => SourceRef.fromJson(source as Map<String, dynamic>))
            .toList(),
      );

  /// Non-streaming tutor call (also the fallback when streaming is unavailable).
  Future<ChatMessage> chat(
    String conceptId,
    String message,
    List<ChatMessage> history, {
    String? activeQuestionId,
    String? lastQuestionId,
    int? lastSelectedIndex,
  }) async {
    final json = await _api.post(
      '/stages/${_id(conceptId)}/chat',
      _chatBody(
        message,
        history,
        activeQuestionId: activeQuestionId,
        lastQuestionId: lastQuestionId,
        lastSelectedIndex: lastSelectedIndex,
      ),
      const Duration(seconds: 240),
    ) as Map<String, dynamic>;
    return _assistant(json);
  }

  /// Streaming tutor call: deltas while the model writes, then one authoritative [ChatDone].
  Stream<ChatStreamEvent> chatStream(
    String conceptId,
    String message,
    List<ChatMessage> history, {
    String? activeQuestionId,
    String? lastQuestionId,
    int? lastSelectedIndex,
  }) async* {
    final events = _api.postJsonLines(
      '/stages/${_id(conceptId)}/chat/stream',
      _chatBody(
        message,
        history,
        activeQuestionId: activeQuestionId,
        lastQuestionId: lastQuestionId,
        lastSelectedIndex: lastSelectedIndex,
      ),
    );
    await for (final json in events) {
      switch (json['type']) {
        case 'delta':
          yield ChatDelta(json['text'] as String? ?? '');
        case 'done':
          yield ChatDone(_assistant(json));
        case 'error':
          yield ChatStreamError(json['message'] as String? ?? '');
      }
    }
  }

  /// Names of server-sent events ("ready", "changed") for one course.
  Stream<String> courseEvents(String courseId) =>
      _api.getEvents('/courses/${_id(courseId)}/stages/events');

  Future<String> startQuiz(String conceptId) async {
    final json =
        await _api.post('/stages/${_id(conceptId)}/quiz/start') as Map<String, dynamic>;
    return json['session_id'] as String;
  }

  Future<NextQuestion> nextQuestion(String sessionId) async {
    final json = await _api.get('/quiz/${_id(sessionId)}/next') as Map<String, dynamic>;
    final question = json['question'] as Map<String, dynamic>?;
    return NextQuestion(
      outcome: QuizOutcome.parse(json['outcome'] as String),
      question: question == null ? null : QuizQuestion.fromJson(question),
    );
  }

  Future<AnswerResult> answer(
    String sessionId,
    String questionId,
    int selectedIndex,
  ) async =>
      AnswerResult.fromJson(
        await _api.post(
          '/quiz/${_id(sessionId)}/answer',
          {'question_id': questionId, 'selected_index': selectedIndex},
        ) as Map<String, dynamic>,
      );

  Future<bool> report(String questionId, String reason, String? note) async {
    final json = await _api.post(
      '/questions/${_id(questionId)}/report',
      {'reason': reason, 'note': note},
    ) as Map<String, dynamic>;
    return json['quarantined'] as bool;
  }

  // ------------------------------------------------------------ placement test
  Future<PlacementStatus> placementStatus(String courseId) async =>
      PlacementStatus.fromJson(
        await _api.get('/courses/${_id(courseId)}/placement') as Map<String, dynamic>,
      );

  Future<PlacementStatus> startPlacement(String courseId) async =>
      PlacementStatus.fromJson(
        await _api.post('/courses/${_id(courseId)}/placement/start')
            as Map<String, dynamic>,
      );

  Future<PlacementStatus> skipPlacement(String courseId) async =>
      PlacementStatus.fromJson(
        await _api.post('/courses/${_id(courseId)}/placement/skip')
            as Map<String, dynamic>,
      );

  Future<PlacementTest> placementTest(String sessionId) async =>
      PlacementTest.fromJson(
        await _api.get('/placement/${_id(sessionId)}/test') as Map<String, dynamic>,
      );

  /// One call with every answer (question id -> chosen option index).
  Future<PlacementResult> submitPlacement(
    String sessionId,
    Map<String, int> answers,
  ) async =>
      PlacementResult.fromJson(
        await _api.post('/placement/${_id(sessionId)}/submit', {
          'answers': [
            for (final e in answers.entries)
              {'question_id': e.key, 'selected_index': e.value},
          ],
        }) as Map<String, dynamic>,
      );
}
