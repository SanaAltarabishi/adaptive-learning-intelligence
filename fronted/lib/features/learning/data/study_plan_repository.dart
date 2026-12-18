import '../../../core/networking/api_client.dart';
import '../domain/study_plan.dart';

class StudyPlanRepository {
  const StudyPlanRepository(this._api);

  final ApiClient _api;

  static String _id(String value) => Uri.encodeComponent(value);

  Future<StudyPlanStatus> current(String courseId) async {
    final response = await _api.get('/courses/${_id(courseId)}/plan');
    return _status(response);
  }

  /// The API answers `null` when the course has no plan yet and a flat plan object
  /// (id, status, plan{...}) otherwise. Both become a StudyPlanStatus.
  static StudyPlanStatus _status(Object? response) {
    if (response is! Map<String, dynamic>) return const StudyPlanStatus();
    if (response.containsKey('generating')) return StudyPlanStatus.fromJson(response);
    return StudyPlanStatus(plan: StudyPlan.fromJson(response));
  }

  Future<StudyPlanStatus> generate(
    String courseId, {
    String? reason,
    String? goal,
    int? dailyMinutes,
  }) async {
    final response = await _api.post(
      '/courses/${_id(courseId)}/plan',
      {
        'reason': reason,
        if (goal != null) 'goal': goal,
        if (dailyMinutes != null) 'daily_minutes': dailyMinutes,
      },
    );
    return _status(response);
  }

  Future<String> accept(String planId) async {
    final response = await _api.post(
      '/plans/${_id(planId)}/accept',
    ) as Map<String, dynamic>;
    return response['acknowledgment'] as String;
  }
}
