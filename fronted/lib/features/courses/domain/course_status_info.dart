class JobInfo {
  const JobInfo({required this.status, required this.attempts, this.lastError});

  final String status;
  final int attempts;
  final String? lastError;

  factory JobInfo.fromJson(Map<String, dynamic> json) => JobInfo(
        status: json['status'] as String? ?? 'unknown',
        attempts: _int(json['attempts']),
        lastError: json['last_error'] as String?,
      );
}

class PipelineStep {
  const PipelineStep({required this.key, required this.state});

  final String key;

  /// done, active or pending.
  final String state;

  factory PipelineStep.fromJson(Map<String, dynamic> json) => PipelineStep(
        key: json['key'] as String? ?? '',
        state: json['state'] as String? ?? 'pending',
      );
}

/// Processing numbers of one of your courses (`GET /courses/{id}/status`).
class CourseStatusInfo {
  const CourseStatusInfo({
    required this.title,
    required this.status,
    required this.detail,
    required this.concepts,
    required this.activeQuestions,
    required this.rejectedQuestions,
    required this.job,
    this.phase = 'unknown',
    this.steps = const [],
    this.placementReady = false,
    this.stagesReady = 0,
    this.stagesGenerating = 0,
    this.stagesFailed = 0,
    this.stagesTotal = 0,
  });

  final String title;
  final String status;
  final String? detail;
  final int concepts;
  final int activeQuestions;
  final int rejectedQuestions;
  final JobInfo? job;

  /// Server-derived pipeline phase: analyzing, planning, preparing_level_test,
  /// generating_stages, ready, failed or empty.
  final String phase;
  final List<PipelineStep> steps;
  final bool placementReady;
  final int stagesReady;
  final int stagesGenerating;
  final int stagesFailed;
  final int stagesTotal;

  /// True while the server is still working: the status keeps refreshing quickly.
  bool get working =>
      phase == 'analyzing' ||
      phase == 'planning' ||
      phase == 'preparing_level_test' ||
      phase == 'generating_stages';

  factory CourseStatusInfo.fromJson(Map<String, dynamic> json) {
    final job = json['job'];
    return CourseStatusInfo(
      title: json['title'] as String? ?? '',
      status: json['status'] as String? ?? 'unknown',
      detail: json['status_detail'] as String?,
      concepts: _int(json['concepts']),
      activeQuestions: _int(json['active_questions']),
      rejectedQuestions: _int(json['rejected_questions']),
      job: job is Map<String, dynamic> ? JobInfo.fromJson(job) : null,
      phase: json['phase'] as String? ?? 'unknown',
      steps: [
        for (final s in (json['steps'] as List? ?? const []))
          if (s is Map<String, dynamic>) PipelineStep.fromJson(s),
      ],
      placementReady: json['placement_ready'] == true,
      stagesReady: _int(json['stages_ready']),
      stagesGenerating: _int(json['stages_generating']),
      stagesFailed: _int(json['stages_failed']),
      stagesTotal: _int(json['stages_total']),
    );
  }
}

int _int(Object? value) => value is num ? value.toInt() : 0;
