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
      appBar: AppBar(
        title: Text(title),
        actions: [
          IconButton(
            tooltip: AppStrings.learningPlan,
            icon: const Icon(Icons.event_note_rounded),
            onPressed: () => context.push(Routes.studyPlan(courseId)),
          ),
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
          data: (data) => _Content(
            courseId: courseId,
            map: data,
            placement: ref.watch(placementStatusProvider(courseId)).valueOrNull,
          ),
        ),
      ),
    );
  }
}

class _Content extends ConsumerStatefulWidget {
  const _Content({required this.courseId, required this.map, this.placement});

  final String courseId;
  final StageMap map;
  final PlacementStatus? placement;

  @override
  ConsumerState<_Content> createState() => _ContentState();
}

class _ContentState extends ConsumerState<_Content> {
  bool _placementBusy = false;

  Future<void> _skipPlacement() async {
    if (_placementBusy) return;
    setState(() => _placementBusy = true);
    try {
      await ref.read(learningRepositoryProvider).skipPlacement(widget.courseId);
      if (mounted) ref.invalidate(placementStatusProvider(widget.courseId));
    } on ApiException catch (error) {
      if (mounted) _snack(context, error.message);
    } on Object {
      if (mounted) _snack(context, AppStrings.errUnknown);
    } finally {
      if (mounted) setState(() => _placementBusy = false);
    }
  }

  Future<void> _startPlacement() async {
    if (_placementBusy) return;
    setState(() => _placementBusy = true);
    try {
      await context.push(Routes.placement(widget.courseId));
      if (mounted) {
        ref.invalidate(placementStatusProvider(widget.courseId));
        ref.invalidate(stageMapProvider(widget.courseId));
      }
    } finally {
      if (mounted) setState(() => _placementBusy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final map = widget.map;
    final placement = widget.placement;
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
        if (placement != null &&
            (placement.state == PlacementState.notStarted ||
                placement.state == PlacementState.active)) ...[
          _PlacementCard(
            resume: placement.state == PlacementState.active,
            busy: _placementBusy,
            onStart: _startPlacement,
            onSkip: _skipPlacement,
          ),
          const SizedBox(height: AppSpacing.md),
        ],
        _SummaryCard(map: map),
        const SizedBox(height: AppSpacing.md),
        _NextUpCard(
          map: map,
          failedStage: failedStage,
          onContinue: recommended == null
              ? null
              : () => context
                  .push(Routes.stage(widget.courseId, recommended.conceptId)),
          onRetryFailed: failedStage == null
              ? null
              : () => _retry(context, failedStage),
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
            onRetry: () => _retry(context, map.stages[i]),
          ),
      ],
    );
  }

  void _open(BuildContext context, StageItem stage) {
    if (stage.isLocked) {
      _snack(context, AppStrings.stageLockedMessage);
      return;
    }
    context.push(Routes.stage(widget.courseId, stage.conceptId));
  }

  Future<void> _retry(BuildContext context, StageItem stage) async {
    try {
      await ref
          .read(stageMapProvider(widget.courseId).notifier)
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

class _PlacementCard extends StatelessWidget {
  const _PlacementCard({
    required this.resume,
    required this.busy,
    required this.onStart,
    required this.onSkip,
  });

  final bool resume;
  final bool busy;
  final VoidCallback onStart;
  final VoidCallback onSkip;

  @override
  Widget build(BuildContext context) => SurfaceCard(
        color: AppColors.primarySoft,
        borderColor: AppColors.primarySoft,
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            const Text(
              AppStrings.placementTitle,
              style: TextStyle(fontSize: 18, fontWeight: FontWeight.w800),
            ),
            const SizedBox(height: AppSpacing.xs),
            const Text(
              AppStrings.placementIntro,
              style: TextStyle(color: AppColors.inkSoft),
            ),
            const SizedBox(height: AppSpacing.md),
            FilledButton(
              onPressed: busy ? null : onStart,
              child: Text(resume ? AppStrings.placementResume : AppStrings.placementStart),
            ),
            TextButton(
              onPressed: busy ? null : onSkip,
              child: const Text(AppStrings.placementSkip),
            ),
          ],
        ),
      );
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
                  style: const TextStyle(fontSize: 16, fontWeight: FontWeight.w700),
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
