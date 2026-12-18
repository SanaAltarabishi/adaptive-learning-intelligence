import 'dart:async';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import '../../../core/constants/app_strings.dart';
import '../../../core/errors/api_exception.dart';
import '../../../core/providers.dart';
import '../../../core/router/routes.dart';
import '../../../core/theme/app_colors.dart';
import '../../../core/theme/app_tokens.dart';
import '../../../core/widgets/async_value_view.dart';
import '../../../core/widgets/status_chip.dart';
import '../../../core/widgets/surface_card.dart';
import '../../auth/application/session_controller.dart';
import '../application/stage_map_controller.dart';
import '../domain/models.dart';
import '../domain/study_plan.dart';

final studyPlanProvider = AsyncNotifierProvider.autoDispose
    .family<StudyPlanController, StudyPlanStatus, String>(StudyPlanController.new);

class StudyPlanController extends AutoDisposeFamilyAsyncNotifier<StudyPlanStatus, String> {
  Timer? _timer;
  var _alive = true;

  @override
  Future<StudyPlanStatus> build(String arg) async {
    ref.watch(sessionControllerProvider.select((s) => s.valueOrNull?.id));
    _alive = true;
    ref.onDispose(() {
      _alive = false;
      _timer?.cancel();
    });
    final status = await ref.read(studyPlanRepositoryProvider).current(arg);
    _schedulePoll(status.generating);
    return status;
  }

  void _schedulePoll(bool active) {
    _timer?.cancel();
    if (!active || !_alive) return;
    _timer = Timer(const Duration(milliseconds: 2500), () async {
      try {
        final next = await ref.read(studyPlanRepositoryProvider).current(arg);
        if (!_alive) return;
        state = AsyncData(next);
        _schedulePoll(next.generating);
      } on Object {
        _schedulePoll(true);
      }
    });
  }

  Future<void> generate({String? reason, String? goal, int? dailyMinutes}) async {
    final next = await ref.read(studyPlanRepositoryProvider).generate(
          arg,
          reason: reason,
          goal: goal,
          dailyMinutes: dailyMinutes,
        );
    if (!_alive) return;
    state = AsyncData(next);
    _schedulePoll(next.generating);
  }

  Future<String> accept(String planId) async {
    final msg = await ref.read(studyPlanRepositoryProvider).accept(planId);
    final current = state.valueOrNull;
    if (_alive && current?.plan != null) {
      final p = current!.plan!;
      state = AsyncData(
        StudyPlanStatus(
          plan: StudyPlan(
            id: p.id,
            status: 'active',
            reason: p.reason,
            goal: p.goal,
            dailyMinutes: p.dailyMinutes,
            title: p.title,
            overview: p.overview,
            milestones: p.milestones,
          ),
        ),
      );
    }
    return msg;
  }
}

class StudyPlanScreen extends ConsumerStatefulWidget {
  const StudyPlanScreen({super.key, required this.courseId});
  final String courseId;

  @override
  ConsumerState<StudyPlanScreen> createState() => _StudyPlanScreenState();
}

class _StudyPlanScreenState extends ConsumerState<StudyPlanScreen> {
  final _reason = TextEditingController();
  final _goal = TextEditingController();
  final _minutes = TextEditingController();
  String? _actionError;
  bool _busy = false;
  bool _prefilled = false;

  @override
  void dispose() {
    _reason.dispose();
    _goal.dispose();
    _minutes.dispose();
    super.dispose();
  }

  Future<void> _generate(StudyPlan? plan) async {
    final reason = _reason.text.trim();
    if ((plan?.isActive ?? false) && reason.isEmpty) {
      setState(() => _actionError = AppStrings.planChangeHint);
      return;
    }
    final mins = int.tryParse(_minutes.text.trim());
    setState(() {
      _busy = true;
      _actionError = null;
    });
    try {
      await ref.read(studyPlanProvider(widget.courseId).notifier).generate(
            reason: reason.isEmpty ? null : reason,
            goal: _goal.text.trim().isEmpty ? null : _goal.text.trim(),
            dailyMinutes: mins?.clamp(5, 240),
          );
      if (mounted) _reason.clear();
    } on ApiException catch (error) {
      if (mounted) setState(() => _actionError = error.message);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _accept(String planId) async {
    setState(() {
      _busy = true;
      _actionError = null;
    });
    try {
      final message =
          await ref.read(studyPlanProvider(widget.courseId).notifier).accept(planId);
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(message)));
      }
    } on ApiException catch (error) {
      if (mounted) setState(() => _actionError = error.message);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final statusAsync = ref.watch(studyPlanProvider(widget.courseId));
    final stages = ref.watch(stageMapProvider(widget.courseId)).valueOrNull;

    ref.listen(studyPlanProvider(widget.courseId), (_, next) {
      final p = next.valueOrNull?.plan;
      if (!_prefilled && p != null) {
        _prefilled = true;
        if (p.goal != null && _goal.text.isEmpty) _goal.text = p.goal!;
        if (p.dailyMinutes != null && _minutes.text.isEmpty) {
          _minutes.text = '${p.dailyMinutes}';
        }
      }
    });

    return Scaffold(
      appBar: AppBar(title: const Text(AppStrings.learningPlan)),
      body: AsyncValueView<StudyPlanStatus>(
        value: statusAsync,
        loadingMessage: AppStrings.planGenerating,
        onRetry: () => ref.invalidate(studyPlanProvider(widget.courseId)),
        data: (status) {
          final plan = status.plan;
          final error = _actionError ?? status.error;
          final locked = _busy || status.generating;

          return ListView(
            padding: const EdgeInsets.all(AppSpacing.lg),
            children: [
              if (status.generating) ...[
                const SurfaceCard(
                  color: AppColors.primarySoft,
                  borderColor: AppColors.primarySoft,
                  child: Row(
                    children: [
                      SizedBox.square(
                        dimension: 20,
                        child: CircularProgressIndicator(strokeWidth: 2.5),
                      ),
                      SizedBox(width: AppSpacing.md),
                      Expanded(
                        child: Text(AppStrings.planGenerating,
                            style: TextStyle(fontWeight: FontWeight.w700)),
                      ),
                    ],
                  ),
                ),
                const SizedBox(height: AppSpacing.md),
              ],
              if (plan == null && !status.generating)
                const Padding(
                  padding: EdgeInsets.only(bottom: AppSpacing.md),
                  child: Text(AppStrings.planEmpty),
                )
              else if (plan != null) ...[
                SurfaceCard(
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Row(
                        children: [
                          Expanded(
                            child: Text(
                              plan.title,
                              style: const TextStyle(
                                  fontSize: 20, fontWeight: FontWeight.w800),
                            ),
                          ),
                          if (plan.isActive)
                            const StatusChip(
                              label: AppStrings.planActive,
                              color: AppColors.success,
                              icon: Icons.check_circle_rounded,
                            ),
                        ],
                      ),
                      const SizedBox(height: AppSpacing.sm),
                      Text(plan.overview, style: const TextStyle(color: AppColors.inkSoft)),
                    ],
                  ),
                ),
                const SizedBox(height: AppSpacing.md),
                for (final milestone in plan.milestones)
                  _MilestoneCard(
                    milestone: milestone,
                    stage: stages?.byId(milestone.conceptId),
                    onOpenStage: (stage) =>
                        context.push(Routes.stage(widget.courseId, stage.conceptId)),
                  ),
              ],
              const SizedBox(height: AppSpacing.sm),
              TextField(
                controller: _goal,
                maxLength: 200,
                enabled: !locked,
                decoration: const InputDecoration(labelText: AppStrings.planGoalHint),
              ),
              const SizedBox(height: AppSpacing.sm),
              TextField(
                controller: _minutes,
                keyboardType: TextInputType.number,
                enabled: !locked,
                decoration: const InputDecoration(labelText: AppStrings.planMinutesHint),
              ),
              if (plan != null) ...[
                const SizedBox(height: AppSpacing.md),
                TextField(
                  controller: _reason,
                  maxLength: 500,
                  maxLines: 2,
                  enabled: !locked,
                  decoration: const InputDecoration(
                    labelText: AppStrings.planChangeHint,
                    alignLabelWithHint: true,
                  ),
                ),
              ],
              if (error != null)
                Padding(
                  padding: const EdgeInsets.only(bottom: AppSpacing.md),
                  child: Text(error, style: const TextStyle(color: AppColors.danger)),
                ),
              const SizedBox(height: AppSpacing.sm),
              if (plan == null)
                FilledButton.icon(
                  onPressed: locked ? null : () => _generate(null),
                  icon: locked
                      ? const SizedBox.square(
                          dimension: 18,
                          child: CircularProgressIndicator(
                              strokeWidth: 2, color: Colors.white),
                        )
                      : const Icon(Icons.auto_awesome_rounded),
                  label: const Text(AppStrings.generatePlan),
                )
              else ...[
                if (!plan.isActive)
                  FilledButton.icon(
                    onPressed: locked ? null : () => _accept(plan.id),
                    icon: const Icon(Icons.check_rounded),
                    label: const Text(AppStrings.acceptPlan),
                  ),
                const SizedBox(height: AppSpacing.sm),
                OutlinedButton.icon(
                  onPressed: locked ? null : () => _generate(plan),
                  icon: const Icon(Icons.auto_awesome_rounded),
                  label: const Text(AppStrings.revisePlan),
                ),
              ],
            ],
          );
        },
      ),
    );
  }
}

class _MilestoneCard extends StatelessWidget {
  const _MilestoneCard({
    required this.milestone,
    required this.stage,
    required this.onOpenStage,
  });

  final PlanMilestone milestone;
  final StageItem? stage;
  final ValueChanged<StageItem> onOpenStage;

  @override
  Widget build(BuildContext context) {
    final openable = stage != null && !stage!.isLocked;
    return Padding(
      padding: const EdgeInsets.only(bottom: AppSpacing.md),
      child: SurfaceCard(
        onTap: openable ? () => onOpenStage(stage!) : null,
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Row(
              children: [
                const Icon(Icons.flag_rounded, color: AppColors.primary),
                const SizedBox(width: AppSpacing.sm),
                Expanded(
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      if (stage != null)
                        Text(
                          '${stage!.order + 1}. ${stage!.name}',
                          style: const TextStyle(
                            fontSize: 13,
                            fontWeight: FontWeight.w800,
                            color: AppColors.primary,
                          ),
                        ),
                      Text(
                        milestone.objective,
                        style: const TextStyle(fontWeight: FontWeight.w700),
                      ),
                    ],
                  ),
                ),
                Text(
                  AppStrings.planMinutes(milestone.estimatedMinutes),
                  style: const TextStyle(fontSize: 12, color: AppColors.inkSoft),
                ),
              ],
            ),
            const SizedBox(height: AppSpacing.sm),
            for (final activity in milestone.activities)
              Padding(
                padding: const EdgeInsets.only(top: AppSpacing.xs),
                child: Text('• $activity', style: const TextStyle(color: AppColors.inkSoft)),
              ),
          ],
        ),
      ),
    );
  }
}
