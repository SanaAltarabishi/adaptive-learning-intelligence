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

/// Admin view of one course's processing (`GET /admin/courses/{id}/status`).
class CourseStatusInfo {
  const CourseStatusInfo({
    required this.title,
    required this.status,
    required this.detail,
    required this.concepts,
    required this.activeQuestions,
    required this.rejectedQuestions,
    required this.job,
  });

  final String title;
  final String status;
  final String? detail;
  final int concepts;
  final int activeQuestions;
  final int rejectedQuestions;
  final JobInfo? job;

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
    );
  }
}

int _int(Object? value) => value is num ? value.toInt() : 0;
