import '../../../core/networking/api_client.dart';
import '../domain/learning_repository.dart';
import '../domain/models.dart';

class ApiLearningRepository implements LearningRepository {
  const ApiLearningRepository(this._api);

  final ApiClient _api;

  static String _id(String value) => Uri.encodeComponent(value);

  @override
  Future<List<Course>> courses() async {
    final json = await _api.get('/courses') as List;
    return json
        .map((item) => Course.fromJson(item as Map<String, dynamic>))
        .toList();
  }

  @override
  Future<StageMap> stageMap(String courseId) async => StageMap.fromJson(
        await _api.get('/courses/${_id(courseId)}/stages') as Map<String, dynamic>,
      );

  @override
  Future<void> retryStage(String conceptId) async {
    await _api.post('/stages/${_id(conceptId)}/retry');
  }

  @override
  Future<ChatMessage> chat(
    String conceptId,
    String message,
    List<ChatMessage> history,
  ) async {
    final json = await _api.post(
      '/stages/${_id(conceptId)}/chat',
      {
        'message': message,
        'history': [
          for (final turn in history.where((m) => !m.isError))
            {'role': turn.role, 'content': turn.content},
        ],
      },
      const Duration(seconds: 240),
    ) as Map<String, dynamic>;
    return ChatMessage(
      role: 'assistant',
      content: json['answer'] as String,
      sources: (json['sources'] as List)
          .map((source) => SourceRef.fromJson(source as Map<String, dynamic>))
          .toList(),
    );
  }

  @override
  Future<String> startQuiz(String conceptId) async {
    final json =
        await _api.post('/stages/${_id(conceptId)}/quiz/start') as Map<String, dynamic>;
    return json['session_id'] as String;
  }

  @override
  Future<NextQuestion> nextQuestion(String sessionId) async {
    final json = await _api.get('/quiz/${_id(sessionId)}/next') as Map<String, dynamic>;
    final question = json['question'] as Map<String, dynamic>?;
    return NextQuestion(
      outcome: QuizOutcome.parse(json['outcome'] as String),
      question: question == null ? null : QuizQuestion.fromJson(question),
    );
  }

  @override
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

  @override
  Future<bool> report(String questionId, String reason, String? note) async {
    final json = await _api.post(
      '/questions/${_id(questionId)}/report',
      {'reason': reason, 'note': note},
    ) as Map<String, dynamic>;
    return json['quarantined'] as bool;
  }
}
