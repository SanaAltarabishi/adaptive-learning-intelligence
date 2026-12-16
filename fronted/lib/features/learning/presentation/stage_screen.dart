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
import '../../../core/widgets/empty_state.dart';
import '../../../core/widgets/rich_message.dart';
import '../../../core/widgets/status_chip.dart';
import '../application/chat_controller.dart';
import '../application/stage_map_controller.dart';
import '../domain/models.dart';
import 'stage_chat_panel.dart';
import 'stage_style.dart';

final stageLessonProvider =
    FutureProvider.autoDispose.family<StageLesson, String>(
  (ref, conceptId) => ref.watch(learningRepositoryProvider).stageLesson(conceptId),
);

/// One stage: the lesson first, then the student chooses to ask the tutor or take the quiz.
class StageScreen extends ConsumerStatefulWidget {
  const StageScreen({super.key, required this.courseId, required this.conceptId});

  final String courseId;
  final String conceptId;

  @override
  ConsumerState<StageScreen> createState() => _StageScreenState();
}

class _StageScreenState extends ConsumerState<StageScreen> {
  // Lesson readiness normally arrives as a server event (stage map refresh below); this slow
  // timer is only a safety net for a missed event.
  static const _maxLessonPolls = 12; // about 3 minutes at 15 s each
  Timer? _lessonPoll;
  var _lessonPolls = 0;

  @override
  void dispose() {
    _lessonPoll?.cancel();
    super.dispose();
  }

  void _openTutor() {
    showModalBottomSheet<void>(
      context: context,
      isScrollControlled: true,
      useSafeArea: true,
      showDragHandle: true,
      builder: (sheetContext) => Padding(
        padding: EdgeInsets.only(bottom: MediaQuery.viewInsetsOf(sheetContext).bottom),
        child: StageChatPanel(conceptId: widget.conceptId),
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    final map = ref.watch(stageMapProvider(widget.courseId));
    final stage = map.valueOrNull?.byId(widget.conceptId);
    final lesson = ref.watch(stageLessonProvider(widget.conceptId));
    ref.listen(stageLessonProvider(widget.conceptId), (_, next) {
      _lessonPoll?.cancel();
      if (next.isLoading || next.valueOrNull?.isPreparing != true) return;
      if (_lessonPolls++ >= _maxLessonPolls) return;
      _lessonPoll = Timer(const Duration(seconds: 15), () {
        ref.invalidate(stageLessonProvider(widget.conceptId));
      });
    });
    // A pushed stage-map update means the worker finished something: re-read a lesson that is
    // still being prepared right away instead of waiting for the safety timer.
    ref.listen(stageMapProvider(widget.courseId), (_, next) {
      final current = ref.read(stageLessonProvider(widget.conceptId)).valueOrNull;
      if (next.hasValue && current != null && (current.isPreparing || current.isUpgrading)) {
        ref.invalidate(stageLessonProvider(widget.conceptId));
      }
    });
    // Keeps the conversation alive while the tutor sheet is closed.
    ref.listen(chatControllerProvider(widget.conceptId), (_, __) {});

    return Scaffold(
      appBar: AppBar(title: Text(stage?.name ?? AppStrings.learningPath)),
      body: stage == null
          ? AsyncValueView<StageMap>(
              value: map,
              onRetry: () => ref.invalidate(stageMapProvider(widget.courseId)),
              data: (_) => const EmptyState(
                icon: Icons.search_off_rounded,
                title: AppStrings.errNotFound,
              ),
            )
          : Column(
              children: [
                _Header(stage: stage),
                Expanded(
                  child: _LessonCard(
                    lesson: lesson,
                    onRetry: () => ref.invalidate(stageLessonProvider(widget.conceptId)),
                  ),
                ),
                if (!stage.isLocked)
                  Padding(
                    padding: const EdgeInsets.symmetric(horizontal: AppSpacing.lg),
                    child: SizedBox(
                      width: double.infinity,
                      child: OutlinedButton.icon(
                        onPressed: _openTutor,
                        icon: const Icon(Icons.chat_bubble_outline_rounded),
                        label: const Text(AppStrings.askAboutConcept),
                      ),
                    ),
                  ),
                _QuizBar(
                  stage: stage,
                  onStart: () async {
                    await context.push(Routes.quiz(widget.courseId, widget.conceptId));
                    if (context.mounted) ref.invalidate(stageMapProvider(widget.courseId));
                  },
                  onRetryGeneration: () async {
                    try {
                      await ref
                          .read(stageMapProvider(widget.courseId).notifier)
                          .retryStage(stage.conceptId);
                      if (context.mounted) {
                        ScaffoldMessenger.of(context).showSnackBar(
                          const SnackBar(content: Text(AppStrings.retryQueued)),
                        );
                      }
                    } on ApiException catch (error) {
                      if (context.mounted) {
                        ScaffoldMessenger.of(context).showSnackBar(
                          SnackBar(content: Text(error.message)),
                        );
                      }
                    }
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
      padding: const EdgeInsets.all(AppSpacing.md),
      decoration: BoxDecoration(
        color: AppColors.surface,
        borderRadius: BorderRadius.circular(AppRadius.lg),
        border: Border.all(color: AppColors.border),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            children: [
              StatusChip(
                label: stage.status.label,
                color: stage.status.color,
                icon: stage.status.icon,
                busy: stage.isGenerating,
              ),
            ],
          ),
          if (description != null && description.isNotEmpty) ...[
            const SizedBox(height: AppSpacing.xs),
            Text(description, style: const TextStyle(fontSize: 13, color: AppColors.inkSoft)),
          ],
          const SizedBox(height: AppSpacing.sm),
          ClipRRect(
            borderRadius: BorderRadius.circular(AppRadius.pill),
            child: LinearProgressIndicator(
              value: stage.pKnown.clamp(0.0, 1.0),
              minHeight: 7,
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

class _LessonCard extends StatelessWidget {
  const _LessonCard({required this.lesson, required this.onRetry});

  final AsyncValue<StageLesson> lesson;
  final VoidCallback onRetry;

  @override
  Widget build(BuildContext context) => Container(
        width: double.infinity,
        margin: const EdgeInsets.fromLTRB(AppSpacing.lg, 0, AppSpacing.lg, AppSpacing.sm),
        padding: const EdgeInsets.all(AppSpacing.md),
        decoration: BoxDecoration(
          color: AppColors.primarySoft,
          borderRadius: BorderRadius.circular(AppRadius.lg),
          border: Border.all(color: AppColors.primary.withAlpha(60)),
        ),
        child: SingleChildScrollView(
          child: lesson.when(
            loading: () => const Row(
              children: [
                SizedBox.square(
                  dimension: 16,
                  child: CircularProgressIndicator(strokeWidth: 2),
                ),
                SizedBox(width: AppSpacing.sm),
                Expanded(child: Text(AppStrings.lessonLoading)),
              ],
            ),
            error: (err, _) => Row(
              children: [
                Expanded(
                  child: Text(errorMessage(err), style: const TextStyle(color: AppColors.danger)),
                ),
                TextButton(onPressed: onRetry, child: const Text(AppStrings.retry)),
              ],
            ),
            data: (data) => Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(
                  data.title,
                  style: const TextStyle(
                    fontSize: 18,
                    fontWeight: FontWeight.w800,
                    color: AppColors.primary,
                  ),
                ),
                const SizedBox(height: AppSpacing.xs),
                if (data.isDraft || data.isUpgrading) ...[
                  Row(
                    children: [
                      const SizedBox.square(
                        dimension: 12,
                        child: CircularProgressIndicator(strokeWidth: 2),
                      ),
                      const SizedBox(width: AppSpacing.sm),
                      Expanded(
                        child: Text(
                          data.isPreparing ? AppStrings.lessonDraft : AppStrings.lessonUpgrading,
                          style: const TextStyle(fontSize: 12, color: AppColors.inkSoft),
                        ),
                      ),
                    ],
                  ),
                  const SizedBox(height: AppSpacing.sm),
                ],
                RichMessage(data.content),
                if (data.sources.isNotEmpty) ...[
                  const SizedBox(height: AppSpacing.md),
                  Wrap(
                    spacing: AppSpacing.xs,
                    runSpacing: AppSpacing.xs,
                    children: [
                      for (final source in data.sources)
                        Chip(
                          visualDensity: VisualDensity.compact,
                          label: Text(
                            '[${source.index}]'
                            '${source.headingPath.isEmpty ? '' : ' ${source.headingPath.last}'}'
                            '${source.page == null ? '' : ' · p.${source.page}'}',
                            style: const TextStyle(fontSize: 11),
                          ),
                        ),
                    ],
                  ),
                ],
              ],
            ),
          ),
        ),
      );
}

class _QuizBar extends StatelessWidget {
  const _QuizBar({
    required this.stage,
    required this.onStart,
    required this.onRetryGeneration,
  });

  final StageItem stage;
  final VoidCallback onStart;
  final VoidCallback onRetryGeneration;

  @override
  Widget build(BuildContext context) {
    if (stage.generationFailed) {
      return SafeArea(
        top: false,
        child: Padding(
          padding: const EdgeInsets.all(AppSpacing.lg),
          child: FilledButton.icon(
            style: FilledButton.styleFrom(backgroundColor: AppColors.danger),
            onPressed: onRetryGeneration,
            icon: const Icon(Icons.refresh_rounded),
            label: const Text('${AppStrings.generationFailed} — ${AppStrings.retryGeneration}'),
          ),
        ),
      );
    }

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



