import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import '../../../core/constants/app_strings.dart';
import '../../../core/errors/api_exception.dart';
import '../../../core/router/routes.dart';
import '../../../core/theme/app_colors.dart';
import '../../../core/theme/app_tokens.dart';
import '../../../core/widgets/async_value_view.dart';
import '../../../core/widgets/progress_ring.dart';
import '../../../core/widgets/surface_card.dart';
import '../application/courses_provider.dart';
import '../application/stage_map_controller.dart';
import '../domain/models.dart';
import 'widget/stage_timeline_tile.dart';

class StageMapScreen extends ConsumerWidget {
  const StageMapScreen({super.key, required this.courseId});

  final String courseId;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final map = ref.watch(stageMapProvider(courseId));
    final title = ref
            .watch(coursesProvider)
            .valueOrNull
            ?.where((course) => course.id == courseId)
            .map((course) => course.title)
            .firstOrNull ??
        AppStrings.learningPath;

    return Scaffold(
      appBar: AppBar(title: Text(title)),
      body: RefreshIndicator(
        onRefresh: () async {
          try {
            ref.invalidate(stageMapProvider(courseId));
            await ref.read(stageMapProvider(courseId).future);
          } on Object {
            // The provider keeps the error; the screen shows it.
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
          onContinue: recommended == null
              ? null
              : () =>
                  context.push(Routes.stage(courseId, recommended.conceptId)),
        ),
        const SizedBox(height: AppSpacing.xl),
        const Text(
          AppStrings.stagesTitle,
          style: TextStyle(fontSize: 20, fontWeight: FontWeight.w800),
        ),
        const SizedBox(height: AppSpacing.md),
        for (var i = 0; i < map.stages.length; i++)
          StageTimelineTile(
            stage: map.stages[i],
            number: i + 1,
            isLast: i == map.stages.length - 1,
            isRecommended: map.stages[i].conceptId == map.recommendedConceptId,
            onTap: () => _open(context, map.stages[i]),
            onRetry: () => _retry(context, ref, map.stages[i]),
          ),
      ],
    );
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
          .showSnackBar(SnackBar(content: Text(message)));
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
  const _NextUpCard({required this.map, required this.onContinue});

  final StageMap map;
  final VoidCallback? onContinue;

  @override
  Widget build(BuildContext context) {
    final stage = map.recommended;

    if (stage == null) {
      if (map.isComplete || map.stages.any((s) => s.generationFailed)) {
        return const SizedBox.shrink();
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
