import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import '../../../core/constants/app_strings.dart';
import '../../../core/logging/app_logger.dart';
import '../../../core/router/routes.dart';
import '../../../core/theme/app_colors.dart';
import '../../../core/theme/app_tokens.dart';
import '../../../core/widgets/error_view.dart';
import '../../../core/widgets/loading_view.dart';
import '../../../core/widgets/rich_message.dart';
import '../../../core/widgets/surface_card.dart';
import '../application/quiz_controller.dart';
import '../application/stage_map_controller.dart';
import '../domain/models.dart';
import 'report_sheet.dart';

class QuizScreen extends ConsumerWidget {
  const QuizScreen({super.key, required this.courseId, required this.conceptId});

  final String courseId;
  final String conceptId;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final provider = quizControllerProvider(conceptId);
    final state = ref.watch(provider);
    final controller = ref.read(provider.notifier);
    final question = state.question;

    // A passed stage takes the student straight back to the path, refreshed, so the
    // next stage is already unlocked (and its questions requested) when the map shows.
    ref.listen<QuizState>(provider, (previous, next) {
      final justFinished =
          previous?.phase != QuizPhase.finished && next.phase == QuizPhase.finished;
      if (!justFinished || !next.passed || !context.mounted) return;
      AppLog.d('Quiz', 'stage $conceptId passed -> back to the map');
      ref.invalidate(stageMapProvider(courseId));
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(content: Text(AppStrings.stageCompleted(next.stars))),
      );
      context.go(Routes.courseMap(courseId));
    });

    return Scaffold(
      appBar: AppBar(
        title: const Text(AppStrings.quizTitle),
        actions: [
          if (question != null && state.phase != QuizPhase.finished)
            IconButton(
              tooltip: AppStrings.reportIssue,
              icon: const Icon(Icons.flag_outlined),
              onPressed: () async {
                final sent = await showReportSheet(context, question.id);
                if (sent && context.mounted) {
                  ScaffoldMessenger.of(context).showSnackBar(
                    const SnackBar(content: Text(AppStrings.reportThanks)),
                  );
                }
              },
            ),
        ],
      ),
      body: switch (state.phase) {
        QuizPhase.loading when question == null =>
          const LoadingView(message: AppStrings.startingQuiz),
        QuizPhase.error => ErrorView(
            message: state.message ?? AppStrings.errUnknown,
            onRetry: controller.retry,
          ),
        QuizPhase.finished => _FinishedView(
            state: state,
            onBack: () => context.pop(),
            onRetry: controller.start,
          ),
        _ => _QuestionView(state: state, controller: controller),
      },
    );
  }
}

class _QuestionView extends StatelessWidget {
  const _QuestionView({required this.state, required this.controller});

  final QuizState state;
  final QuizController controller;

  @override
  Widget build(BuildContext context) {
    final question = state.question;
    if (question == null) return const LoadingView();

    final result = state.result;
    final busy =
        state.phase == QuizPhase.submitting || state.phase == QuizPhase.loading;

    return Column(
      children: [
        Expanded(
          child: ListView(
            padding: const EdgeInsets.all(AppSpacing.xl),
            children: [
              Text(
                AppStrings.questionNumber(state.answered + 1),
                style: const TextStyle(
                  fontSize: 13,
                  fontWeight: FontWeight.w700,
                  color: AppColors.primary,
                ),
              ),
              const SizedBox(height: AppSpacing.sm),
              RichMessage(
                question.stem,
                style: const TextStyle(
                  fontSize: 20,
                  height: 1.35,
                  fontWeight: FontWeight.w700,
                ),
              ),
              const SizedBox(height: AppSpacing.xl),
              for (var i = 0; i < question.options.length; i++)
                Padding(
                  padding: const EdgeInsets.only(bottom: AppSpacing.md),
                  child: _OptionTile(
                    index: i,
                    text: question.options[i],
                    selected: state.selectedIndex == i,
                    correctIndex: result?.correctIndex,
                    revealed: result != null,
                    onTap: result == null && !busy ? () => controller.select(i) : null,
                  ),
                ),
              if (state.message != null)
                Text(
                  state.message!,
                  style: const TextStyle(color: AppColors.danger),
                ),
              if (result != null) _Feedback(result: result),
            ],
          ),
        ),
        SafeArea(
          top: false,
          child: Padding(
            padding: const EdgeInsets.all(AppSpacing.lg),
            child: result == null
                ? FilledButton(
                    onPressed: state.selectedIndex == null || busy
                        ? null
                        : controller.submit,
                    child: busy
                        ? const SizedBox.square(
                            dimension: 22,
                            child: CircularProgressIndicator(
                              strokeWidth: 2.5,
                              color: Colors.white,
                            ),
                          )
                        : const Text(AppStrings.submitAnswer),
                  )
                : FilledButton(
                    onPressed: controller.advance,
                    child: Text(
                      result.outcome == QuizOutcome.keepGoing
                          ? AppStrings.nextQuestion
                          : AppStrings.seeResult,
                    ),
                  ),
          ),
        ),
      ],
    );
  }
}

class _OptionTile extends StatelessWidget {
  const _OptionTile({
    required this.index,
    required this.text,
    required this.selected,
    required this.revealed,
    required this.correctIndex,
    required this.onTap,
  });

  final int index;
  final String text;
  final bool selected;
  final bool revealed;
  final int? correctIndex;
  final VoidCallback? onTap;

  @override
  Widget build(BuildContext context) {
    Color border = AppColors.border;
    Color? fill;
    IconData? trailing;
    Color accent = AppColors.primary;

    if (revealed) {
      if (index == correctIndex) {
        border = AppColors.success;
        fill = const Color(0xFFECFDF3);
        trailing = Icons.check_circle_rounded;
        accent = AppColors.success;
      } else if (selected) {
        border = AppColors.danger;
        fill = const Color(0xFFFEF3F2);
        trailing = Icons.cancel_rounded;
        accent = AppColors.danger;
      }
    } else if (selected) {
      border = AppColors.primary;
      fill = AppColors.primarySoft;
    }

    return SurfaceCard(
      onTap: onTap,
      color: fill,
      borderColor: border,
      padding: const EdgeInsets.all(AppSpacing.md),
      child: Row(
        children: [
          CircleAvatar(
            radius: 15,
            backgroundColor: selected || (revealed && index == correctIndex)
                ? accent
                : AppColors.canvas,
            child: Text(
              String.fromCharCode(65 + index),
              style: TextStyle(
                fontSize: 13,
                fontWeight: FontWeight.w700,
                color: selected || (revealed && index == correctIndex)
                    ? Colors.white
                    : AppColors.inkSoft,
              ),
            ),
          ),
          const SizedBox(width: AppSpacing.md),
          Expanded(
            child: RichMessage(
              text,
              selectable: false,
              style: const TextStyle(fontSize: 15),
            ),
          ),
          if (trailing != null) Icon(trailing, color: accent),
        ],
      ),
    );
  }
}

class _Feedback extends StatelessWidget {
  const _Feedback({required this.result});

  final AnswerResult result;

  @override
  Widget build(BuildContext context) {
    final color = result.correct ? AppColors.success : AppColors.danger;
    final explanation = result.explanation;
    return Padding(
      padding: const EdgeInsets.only(top: AppSpacing.sm),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(
            result.correct ? AppStrings.correct : AppStrings.incorrect,
            style: TextStyle(fontSize: 17, fontWeight: FontWeight.w800, color: color),
          ),
          if (explanation != null && explanation.isNotEmpty) ...[
            const SizedBox(height: AppSpacing.xs),
            RichMessage(
              explanation,
              style: const TextStyle(color: AppColors.inkSoft),
            ),
          ],
          const SizedBox(height: AppSpacing.md),
          ClipRRect(
            borderRadius: BorderRadius.circular(AppRadius.pill),
            child: LinearProgressIndicator(
              value: result.pKnown.clamp(0.0, 1.0),
              minHeight: 8,
              color: AppColors.primary,
              backgroundColor: AppColors.border,
            ),
          ),
          const SizedBox(height: AppSpacing.xs),
          Text(
            AppStrings.masteryEstimate((result.pKnown.clamp(0.0, 1.0) * 100).round()),
            style: const TextStyle(fontSize: 12, color: AppColors.inkSoft),
          ),
        ],
      ),
    );
  }
}

class _FinishedView extends StatelessWidget {
  const _FinishedView({
    required this.state,
    required this.onBack,
    required this.onRetry,
  });

  final QuizState state;
  final VoidCallback onBack;
  final VoidCallback onRetry;

  @override
  Widget build(BuildContext context) {
    final passed = state.passed;
    final color = passed ? AppColors.success : AppColors.warning;
    return Center(
      child: Padding(
        padding: const EdgeInsets.all(AppSpacing.xl),
        child: ConstrainedBox(
          constraints: const BoxConstraints(maxWidth: 420),
          child: Column(
            mainAxisSize: MainAxisSize.min,
            children: [
              Container(
                width: 88,
                height: 88,
                decoration: BoxDecoration(
                  color: color.withAlpha(30),
                  shape: BoxShape.circle,
                ),
                child: Icon(
                  passed ? Icons.emoji_events_rounded : Icons.refresh_rounded,
                  size: 44,
                  color: color,
                ),
              ),
              const SizedBox(height: AppSpacing.lg),
              Text(
                passed ? AppStrings.passedTitle : AppStrings.failedTitle,
                style: const TextStyle(fontSize: 24, fontWeight: FontWeight.w800),
              ),
              if (passed) ...[
                const SizedBox(height: AppSpacing.md),
                Row(
                  mainAxisAlignment: MainAxisAlignment.center,
                  children: [
                    for (var i = 0; i < 3; i++)
                      Icon(
                        i < state.stars ? Icons.star_rounded : Icons.star_outline_rounded,
                        size: 36,
                        color: AppColors.warning,
                      ),
                  ],
                ),
              ],
              const SizedBox(height: AppSpacing.sm),
              Text(
                passed ? AppStrings.passedMessage : AppStrings.failedMessage,
                textAlign: TextAlign.center,
                style: const TextStyle(color: AppColors.inkSoft),
              ),
              const SizedBox(height: AppSpacing.xl),
              FilledButton(
                onPressed: onBack,
                child: const Text(AppStrings.backToPath),
              ),
              if (!passed) ...[
                const SizedBox(height: AppSpacing.sm),
                TextButton(onPressed: onRetry, child: const Text(AppStrings.tryAgain)),
              ],
            ],
          ),
        ),
      ),
    );
  }
}
