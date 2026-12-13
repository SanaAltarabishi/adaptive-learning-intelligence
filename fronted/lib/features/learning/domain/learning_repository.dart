import 'models.dart';

abstract interface class LearningRepository {
  Future<List<Course>> courses();
  Future<StageMap> stageMap(String courseId);
  Future<void> retryStage(String conceptId);
  Future<ChatMessage> chat(
    String conceptId,
    String message,
    List<ChatMessage> history,
  );
  Future<String> startQuiz(String conceptId);
  Future<NextQuestion> nextQuestion(String sessionId);
  Future<AnswerResult> answer(
    String sessionId,
    String questionId,
    int selectedIndex,
  );
  Future<bool> report(String questionId, String reason, String? note);
}
