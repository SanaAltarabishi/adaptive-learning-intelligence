import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import '../../../core/constants/app_strings.dart';
import '../../../core/router/routes.dart';
import '../../../core/theme/app_colors.dart';
import '../../../core/theme/app_tokens.dart';
import '../../../core/widgets/async_value_view.dart';
import '../../../core/widgets/empty_state.dart';
import '../../../core/widgets/status_chip.dart';
import '../application/stage_map_controller.dart';
import '../domain/models.dart';
import 'stage_chat_panel.dart';
import 'stage_style.dart';

/// One stage: header, tutor chat, and the entry point to the quiz.
/// It reads the live stage map, so the quiz button unlocks the moment questions are ready.
class StageScreen extends ConsumerWidget {
  const StageScreen({super.key, required this.courseId, required this.conceptId});

  final String courseId;
  final String conceptId;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final map = ref.watch(stageMapProvider(courseId));
    final stage = map.valueOrNull?.byId(conceptId);

    return Scaffold(
      appBar: AppBar(title: Text(stage?.name ?? AppStrings.learningPath)),
      body: stage == null
          ? AsyncValueView<StageMap>(
              value: map,
              onRetry: () => ref.invalidate(stageMapProvider(courseId)),
              data: (_) => const EmptyState(
                icon: Icons.search_off_rounded,
                title: AppStrings.errNotFound,
              ),
            )
          : Column(
              children: [
                _Header(stage: stage),
                Expanded(child: StageChatPanel(conceptId: conceptId)),
                _QuizBar(
                  stage: stage,
                  onStart: () async {
                    await context.push(Routes.quiz(courseId, conceptId));
                    if (context.mounted) ref.invalidate(stageMapProvider(courseId));
                  },
                ),
              ],
            ),
    );
  }
}

class _Header extends StatelessWidget {
  const _Header({required this.stage});

  final StageItem stage;

  @override
  Widget build(BuildContext context) {
    final description = stage.description;
    return Container(
      width: double.infinity,
      margin: const EdgeInsets.fromLTRB(AppSpacing.lg, 0, AppSpacing.lg, AppSpacing.sm),
      padding: const EdgeInsets.all(AppSpacing.lg),
      decoration: BoxDecoration(
        color: AppColors.surface,
        borderRadius: BorderRadius.circular(AppRadius.lg),
        border: Border.all(color: AppColors.border),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          StatusChip(
            label: stage.status.label,
            color: stage.status.color,
            icon: stage.status.icon,
            busy: stage.isGenerating,
          ),
          if (description != null && description.isNotEmpty) ...[
            const SizedBox(height: AppSpacing.sm),
            Text(description, style: const TextStyle(color: AppColors.inkSoft)),
          ],
          const SizedBox(height: AppSpacing.md),
          ClipRRect(
            borderRadius: BorderRadius.circular(AppRadius.pill),
            child: LinearProgressIndicator(
              value: stage.pKnown.clamp(0.0, 1.0),
              minHeight: 8,
              color: stage.status.color,
              backgroundColor: stage.status.color.withAlpha(40),
            ),
          ),
          const SizedBox(height: AppSpacing.xs),
          Text(
            AppStrings.masteryEstimate(stage.masteryPercent),
            style: const TextStyle(fontSize: 12, color: AppColors.inkSoft),
          ),
        ],
      ),
    );
  }
}

class _QuizBar extends StatelessWidget {
  const _QuizBar({required this.stage, required this.onStart});

  final StageItem stage;
  final VoidCallback onStart;

  @override
  Widget build(BuildContext context) {
    final label = stage.isPreparing
        ? AppStrings.preparingQuiz
        : stage.isMastered
            ? AppStrings.retakeQuiz
            : stage.status == StageStatus.inProgress
                ? AppStrings.resumeQuiz
                : AppStrings.startQuiz;

    return SafeArea(
      top: false,
      child: Padding(
        padding: const EdgeInsets.all(AppSpacing.lg),
        child: FilledButton.icon(
          onPressed: stage.isPlayable ? onStart : null,
          icon: stage.isGenerating
              ? const SizedBox.square(
                  dimension: 18,
                  child: CircularProgressIndicator(strokeWidth: 2),
                )
              : const Icon(Icons.quiz_rounded),
          label: Text(stage.isLocked ? AppStrings.stageLockedBanner : label),
        ),
      ),
    );
  }
}
