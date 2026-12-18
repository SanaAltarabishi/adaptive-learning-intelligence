class StudyPlanStatus {
  const StudyPlanStatus({
    this.plan,
    this.generating = false,
    this.error,
  });

  final StudyPlan? plan;
  final bool generating;
  final String? error;

  factory StudyPlanStatus.fromJson(Map<String, dynamic> json) => StudyPlanStatus(
        plan: json['plan'] is Map<String, dynamic>
            ? StudyPlan.fromJson(json['plan'] as Map<String, dynamic>)
            : null,
        generating: json['generating'] as bool? ?? false,
        error: json['error'] as String?,
      );
}

class StudyPlan {
  const StudyPlan({
    required this.id,
    required this.status,
    required this.title,
    required this.overview,
    required this.milestones,
    this.reason,
    this.goal,
    this.dailyMinutes,
  });

  factory StudyPlan.fromJson(Map<String, dynamic> json) {
    final plan = json['plan'] as Map<String, dynamic>;
    return StudyPlan(
      id: json['id'] as String,
      status: json['status'] as String,
      reason: json['reason'] as String?,
      goal: json['goal'] as String?,
      dailyMinutes: (json['daily_minutes'] as num?)?.toInt(),
      title: plan['title'] as String,
      overview: plan['overview'] as String,
      milestones: (plan['milestones'] as List)
          .map((item) => PlanMilestone.fromJson(item as Map<String, dynamic>))
          .toList(),
    );
  }

  final String id;
  final String status;
  final String? reason;
  final String? goal;
  final int? dailyMinutes;
  final String title;
  final String overview;
  final List<PlanMilestone> milestones;

  bool get isActive => status == 'active';
}

class PlanMilestone {
  const PlanMilestone({
    required this.conceptId,
    required this.objective,
    required this.activities,
    required this.estimatedMinutes,
  });

  factory PlanMilestone.fromJson(Map<String, dynamic> json) => PlanMilestone(
        conceptId: json['concept_id'] as String,
        objective: json['objective'] as String,
        activities: (json['activities'] as List).cast<String>(),
        estimatedMinutes: (json['estimated_minutes'] as num).toInt(),
      );

  final String conceptId;
  final String objective;
  final List<String> activities;
  final int estimatedMinutes;
}
