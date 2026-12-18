import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import '../../../core/widgets/status_chip.dart';
import 'stage_style.dart';
import '../../../core/constants/app_strings.dart';
import '../../../core/errors/api_exception.dart';
import '../../../core/router/routes.dart';
import '../../../core/theme/app_colors.dart';
import '../../../core/theme/app_tokens.dart';
import '../../../core/widgets/async_value_view.dart';
import '../../../core/widgets/error_view.dart';
import '../../../core/widgets/progress_ring.dart';
import '../../../core/widgets/surface_card.dart';
import '../application/courses_provider.dart';
import '../application/stage_map_controller.dart';
import '../domain/models.dart';
import 'placement_screen.dart';
import 'widget/stage_timeline_tile.dart';

class StageMapScreen extends ConsumerWidget {
  const StageMapScreen({super.key, required this.courseId});

  final String courseId;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    // The level test comes first: no stages are shown until it is done or skipped.
    final placement = ref.watch(placementStatusProvider(courseId));
    switch (placement.valueOrNull?.state) {
      case null:
        return Scaffold(
          appBar: AppBar(),
          body: placement.hasError
              ? ErrorView(
                  message: AppStrings.errUnknown,
                  onRetry: () =>
                      ref.invalidate(placementStatusProvider(courseId)),
                )
              : const Center(child: CircularProgressIndicator()),
        );
      case PlacementState.preparing:
      case PlacementState.notStarted:
      case PlacementState.active:
        return PlacementScreen(courseId: courseId);
      case PlacementState.done:
      case PlacementState.skipped:
      case PlacementState.unavailable: // e.g. the student already has progress
        break;
    }

    final map = ref.watch(stageMapProvider(courseId));
    final title = ref
            .watch(coursesProvider)
            .valueOrNull
            ?.where((course) => course.id == courseId)
            .map((course) => course.title)
            .firstOrNull ??
        AppStrings.learningPath;

    return Scaffold(
      appBar: AppBar(
        title: Text(title),
        actions: [
          // IconButton(
          //   tooltip: AppStrings.learningPlan,
          //   icon: const Icon(Icons.event_note_rounded),
          //   onPressed: () => context.push(Routes.studyPlan(courseId)),
          // ),
          IconButton(
            tooltip: AppStrings.progressTitle,
            icon: const Icon(Icons.bar_chart_rounded),
            onPressed: () => context.push(Routes.progress(courseId)),
          ),
        ],
      ),
      body: RefreshIndicator(
        onRefresh: () async {
          try {
            ref.invalidate(stageMapProvider(courseId));
            await ref.read(stageMapProvider(courseId).future);
          } on Object {
            // Provider keeps the error; UI renders it.
          }
        },
        child: AsyncValueView<StageMap>(
          value: map,
          onRetry: () => ref.invalidate(stageMapProvider(courseId)),
          data: (data) => _Content(courseId: courseId, map: data),
        ),
      ),
    );
  }
}

class _Content extends ConsumerWidget {
  const _Content({required this.courseId, required this.map});

  final String courseId;
  final StageMap map;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final recommended = map.recommended;
    final failedStage = map.stages.where((s) => s.generationFailed).firstOrNull;

    return ListView(
      physics: const AlwaysScrollableScrollPhysics(),
      padding: const EdgeInsets.fromLTRB(
        AppSpacing.xl,
        AppSpacing.sm,
        AppSpacing.xl,
        AppSpacing.xxl,
      ),
      children: [
        _SummaryCard(map: map),
        const SizedBox(height: AppSpacing.md),
        _NextUpCard(
          map: map,
          failedStage: failedStage,
          onContinue: recommended == null
              ? null
              : () =>
                  context.push(Routes.stage(courseId, recommended.conceptId)),
          onRetryFailed: failedStage == null
              ? null
              : () => _retry(context, ref, failedStage),
        ),
        const SizedBox(height: AppSpacing.xl),
        const Text(
          AppStrings.stagesTitle,
          style: TextStyle(fontSize: 20, fontWeight: FontWeight.w800),
        ),
        const SizedBox(height: AppSpacing.md),
        // for (var i = 0; i < map.stages.length; i++)

        // StageTimelineTile(
        //   stage: map.stages[i],
        //   number: i + 1,
        //   isLast: i == map.stages.length - 1,
        //   isRecommended: map.stages[i].conceptId == map.recommendedConceptId,
        //   onTap: () => _open(context, map.stages[i]),
        //   onRetry: () => _retry(context, ref, map.stages[i]),
        // ),
        ..._stageTiles(context, ref),
      ],
    );
  }

  List<Widget> _stageTiles(BuildContext context, WidgetRef ref) {
    if (!map.stages.any((s) => s.level > 0)) {
      return [
        for (var i = 0; i < map.stages.length; i++)
          StageTimelineTile(
            stage: map.stages[i],
            number: i + 1,
            isLast: i == map.stages.length - 1,
            isRecommended: map.stages[i].conceptId == map.recommendedConceptId,
            onTap: () => _open(context, map.stages[i]),
            onRetry: () => _retry(context, ref, map.stages[i]),
          ),
      ];
    }
    final stages = [...map.stages]..sort((a, b) {
        final byLevel = a.level.compareTo(b.level);
        return byLevel != 0 ? byLevel : a.order.compareTo(b.order);
      });
    final levels = <int, List<StageItem>>{};
    for (final s in stages) {
      levels.putIfAbsent(s.level, () => []).add(s);
    }
    final keys = levels.keys.toList()..sort();
    final widgets = <Widget>[];
    for (var k = 0; k < keys.length; k++) {
      widgets.add(
        _LevelCard(
          step: k + 1,
          total: keys.length,
          stages: levels[keys[k]]!,
          recommendedId: map.recommendedConceptId,
          onTap: (s) => _open(context, s),
          onRetry: (s) => _retry(context, ref, s),
        ),
      );
      if (k < keys.length - 1) widgets.add(const _LevelConnector());
    }
    return widgets;
  }

  void _open(BuildContext context, StageItem stage) {
    if (stage.isLocked) {
      _snack(context, AppStrings.stageLockedMessage);
      return;
    }
    context.push(Routes.stage(courseId, stage.conceptId));
  }

  Future<void> _retry(
      BuildContext context, WidgetRef ref, StageItem stage) async {
    try {
      await ref
          .read(stageMapProvider(courseId).notifier)
          .retryStage(stage.conceptId);
      if (context.mounted) _snack(context, AppStrings.retryQueued);
    } on ApiException catch (error) {
      if (context.mounted) _snack(context, error.message);
    }
  }

  void _snack(BuildContext context, String message) =>
      ScaffoldMessenger.of(context)
        ..hideCurrentSnackBar()
        ..showSnackBar(SnackBar(content: Text(message)));
}

class _SummaryCard extends StatelessWidget {
  const _SummaryCard({required this.map});
  final StageMap map;

  @override
  Widget build(BuildContext context) {
    final remaining = map.total - map.masteredCount;
    return SurfaceCard(
      child: Row(
        children: [
          ProgressRing(
            value: map.progress,
            child: Text(
              '${(map.progress * 100).round()}%',
              style: const TextStyle(fontSize: 20, fontWeight: FontWeight.w800),
            ),
          ),
          const SizedBox(width: AppSpacing.lg),
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(
                  AppStrings.stagesMastered(map.masteredCount, map.total),
                  style: const TextStyle(
                      fontSize: 16, fontWeight: FontWeight.w700),
                ),
                const SizedBox(height: AppSpacing.xs),
                Text(
                  map.isComplete
                      ? AppStrings.allDone
                      : AppStrings.stagesRemaining(remaining),
                  style: const TextStyle(color: AppColors.inkSoft),
                ),
              ],
            ),
          ),
        ],
      ),
    );
  }
}

class _NextUpCard extends StatelessWidget {
  const _NextUpCard({
    required this.map,
    required this.failedStage,
    required this.onContinue,
    required this.onRetryFailed,
  });

  final StageMap map;
  final StageItem? failedStage;
  final VoidCallback? onContinue;
  final VoidCallback? onRetryFailed;

  @override
  Widget build(BuildContext context) {
    final stage = map.recommended;

    if (stage == null) {
      if (map.isComplete) return const SizedBox.shrink();
      if (failedStage != null) {
        return SurfaceCard(
          color: const Color(0xFFFEF3F2),
          borderColor: AppColors.danger,
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text(
                '${failedStage!.name} — ${AppStrings.generationFailed}',
                style: const TextStyle(
                    fontWeight: FontWeight.w700, color: AppColors.danger),
              ),
              const SizedBox(height: AppSpacing.sm),
              FilledButton.icon(
                onPressed: onRetryFailed,
                icon: const Icon(Icons.refresh_rounded),
                label: const Text(AppStrings.retryGeneration),
              ),
            ],
          ),
        );
      }
      return const SurfaceCard(
        color: AppColors.primarySoft,
        borderColor: AppColors.primarySoft,
        child: Row(
          children: [
            SizedBox.square(
              dimension: 22,
              child: CircularProgressIndicator(strokeWidth: 2.5),
            ),
            SizedBox(width: AppSpacing.lg),
            Expanded(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(
                    AppStrings.preparingFirstStage,
                    style: TextStyle(fontWeight: FontWeight.w700),
                  ),
                  SizedBox(height: AppSpacing.xs),
                  Text(
                    AppStrings.preparingFirstStageHint,
                    style: TextStyle(fontSize: 12, color: AppColors.inkSoft),
                  ),
                ],
              ),
            ),
          ],
        ),
      );
    }

    return SurfaceCard(
      color: AppColors.primarySoft,
      borderColor: AppColors.primarySoft,
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          const Text(
            AppStrings.upNext,
            style: TextStyle(
              fontSize: 12,
              fontWeight: FontWeight.w700,
              color: AppColors.primary,
            ),
          ),
          const SizedBox(height: AppSpacing.xs),
          Text(
            stage.name,
            style: const TextStyle(fontSize: 18, fontWeight: FontWeight.w800),
          ),
          const SizedBox(height: AppSpacing.md),
          FilledButton(
            onPressed: onContinue,
            child: const Text(AppStrings.continueLearning),
          ),
        ],
      ),
    );
  }
}

class _LevelConnector extends StatelessWidget {
  const _LevelConnector();

  @override
  Widget build(BuildContext context) => const Padding(
        padding: EdgeInsets.symmetric(vertical: AppSpacing.xs),
        child: Center(
          child:
              Icon(Icons.keyboard_arrow_down_rounded, color: AppColors.inkSoft),
        ),
      );
}

class _LevelCard extends StatelessWidget {
  const _LevelCard({
    required this.step,
    required this.total,
    required this.stages,
    required this.recommendedId,
    required this.onTap,
    required this.onRetry,
  });

  final int step;
  final int total;
  final List<StageItem> stages;
  final String? recommendedId;
  final void Function(StageItem) onTap;
  final void Function(StageItem) onRetry;

  @override
  Widget build(BuildContext context) {
    final parallel = stages.length > 1;
    final done = stages.every((s) => s.isMastered);
    return Container(
      padding: const EdgeInsets.all(AppSpacing.md),
      decoration: BoxDecoration(
        color:
            parallel ? AppColors.primarySoft.withAlpha(110) : AppColors.surface,
        borderRadius: BorderRadius.circular(AppRadius.lg),
        border: Border.all(
          color: parallel ? AppColors.primary.withAlpha(90) : AppColors.border,
        ),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            children: [
              CircleAvatar(
                radius: 13,
                backgroundColor: AppColors.primary,
                child: done
                    ? const Icon(Icons.check_rounded,
                        size: 16, color: Colors.white)
                    : Text(
                        '$step',
                        style: const TextStyle(
                          color: Colors.white,
                          fontSize: 13,
                          fontWeight: FontWeight.w800,
                        ),
                      ),
              ),
              const SizedBox(width: AppSpacing.sm),
              Text(
                AppStrings.stepOf(step, total),
                style:
                    const TextStyle(fontSize: 15, fontWeight: FontWeight.w800),
              ),
            ],
          ),
          if (parallel) ...[
            const SizedBox(height: AppSpacing.xs),
            Row(
              children: [
                const Icon(Icons.call_split_rounded,
                    size: 16, color: AppColors.primary),
                const SizedBox(width: AppSpacing.xs),
                Expanded(
                  child: Text(
                    AppStrings.independentStages(stages.length),
                    style: const TextStyle(
                      fontSize: 12,
                      fontWeight: FontWeight.w700,
                      color: AppColors.primary,
                    ),
                  ),
                ),
              ],
            ),
          ],
          for (final s in stages)
            _StageRow(
              stage: s,
              recommended: s.conceptId == recommendedId,
              onTap: () => onTap(s),
              onRetry: () => onRetry(s),
            ),
        ],
      ),
    );
  }
}

class _StageRow extends StatelessWidget {
  const _StageRow({
    required this.stage,
    required this.recommended,
    required this.onTap,
    required this.onRetry,
  });

  final StageItem stage;
  final bool recommended;
  final VoidCallback onTap;
  final VoidCallback onRetry;

  @override
  Widget build(BuildContext context) {
    final locked = stage.isLocked;
    return Padding(
      padding: const EdgeInsets.only(top: AppSpacing.sm),
      child: Opacity(
        opacity: locked ? 0.6 : 1,
        child: InkWell(
          onTap: onTap,
          borderRadius: BorderRadius.circular(12),
          child: Container(
            width: double.infinity,
            padding: const EdgeInsets.all(AppSpacing.md),
            decoration: BoxDecoration(
              color: AppColors.surface,
              borderRadius: BorderRadius.circular(12),
              border: Border.all(
                color: recommended ? AppColors.primary : AppColors.border,
                width: recommended ? 2 : 1,
              ),
            ),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                if (recommended)
                  const Padding(
                    padding: EdgeInsets.only(bottom: AppSpacing.xs),
                    child: Text(
                      AppStrings.upNext,
                      style: TextStyle(
                        fontSize: 11,
                        fontWeight: FontWeight.w800,
                        color: AppColors.primary,
                      ),
                    ),
                  ),
                Row(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Expanded(
                      child: Text(
                        stage.name,
                        style: const TextStyle(
                            fontSize: 15, fontWeight: FontWeight.w700),
                      ),
                    ),
                    const SizedBox(width: AppSpacing.sm),
                    StatusChip(
                      label: stage.status.label,
                      color: stage.status.color,
                      icon: stage.status.icon,
                      busy: stage.isGenerating,
                    ),
                  ],
                ),
                if (stage.requires.isNotEmpty) ...[
                  const SizedBox(height: AppSpacing.xs),
                  Row(
                    children: [
                      Icon(
                        locked
                            ? Icons.lock_outline_rounded
                            : Icons.lock_open_rounded,
                        size: 14,
                        color: AppColors.inkSoft,
                      ),
                      const SizedBox(width: AppSpacing.xs),
                      Expanded(
                        child: Text(
                          locked
                              ? AppStrings.needs(stage.requires)
                              : AppStrings.unlockedBy(stage.requires),
                          style: const TextStyle(
                              fontSize: 11, color: AppColors.inkSoft),
                        ),
                      ),
                    ],
                  ),
                ],
                if (stage.status == StageStatus.inProgress ||
                    stage.isMastered) ...[
                  const SizedBox(height: AppSpacing.sm),
                  ClipRRect(
                    borderRadius: BorderRadius.circular(AppRadius.pill),
                    child: LinearProgressIndicator(
                      value: stage.pKnown.clamp(0.0, 1.0),
                      minHeight: 6,
                      color: stage.status.color,
                      backgroundColor: stage.status.color.withAlpha(40),
                    ),
                  ),
                ],
                if (stage.generationFailed)
                  TextButton.icon(
                    onPressed: onRetry,
                    icon: const Icon(Icons.refresh_rounded, size: 16),
                    label: const Text(AppStrings.retryGeneration),
                  ),
              ],
            ),
          ),
        ),
      ),
    );
  }
}
