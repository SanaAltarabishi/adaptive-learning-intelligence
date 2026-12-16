import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../../core/constants/app_strings.dart';
import '../../../core/constants/placement_strings.dart';
import '../../../core/theme/app_colors.dart';
import '../../../core/theme/app_tokens.dart';
import '../../../core/widgets/error_view.dart';
import '../../../core/widgets/surface_card.dart';
import '../application/placement_controller.dart';
import '../domain/models.dart';

class PlacementScreen extends ConsumerWidget {
  const PlacementScreen({super.key, required this.courseId});

  final String courseId;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final state = ref.watch(placementControllerProvider(courseId));
    final controller = ref.read(placementControllerProvider(courseId).notifier);

    return Scaffold(
      appBar: AppBar(
        title: const Text(AppStrings.placementTitle),
        actions: [
          if (state.ui != PlacementUi.done)
            TextButton(
              onPressed: state.submitting
                  ? null
                  : () async {
                      final skipped = await controller.skip();
                      if (skipped && context.mounted) Navigator.of(context).maybePop();
                    },
              child: const Text(AppStrings.placementSkip),
            ),
        ],
      ),
      body: SafeArea(
        child: switch (state.ui) {
          PlacementUi.loading => const Center(child: CircularProgressIndicator()),
          PlacementUi.waiting => const _Waiting(),
          PlacementUi.test => _TestView(
              state: state,
              onSelect: controller.select,
              onSubmit: controller.submit,
            ),
          PlacementUi.done => _DoneView(
              result: state.result,
              onFinish: () => Navigator.of(context).maybePop(),
            ),
          PlacementUi.error => ErrorView(
              message: state.error ?? AppStrings.errUnknown,
              onRetry: controller.retry,
            ),
        },
      ),
    );
  }
}

class _Waiting extends StatelessWidget {
  const _Waiting();

  @override
  Widget build(BuildContext context) => const Center(
        child: Padding(
          padding: EdgeInsets.all(AppSpacing.xl),
          child: Column(
            mainAxisSize: MainAxisSize.min,
            children: [
              CircularProgressIndicator(),
              SizedBox(height: AppSpacing.lg),
              Text(
                PlacementStrings.waitingTitle,
                textAlign: TextAlign.center,
                style: TextStyle(fontSize: 18, fontWeight: FontWeight.w700),
              ),
              SizedBox(height: AppSpacing.xs),
              Text(
                PlacementStrings.waitingHint,
                textAlign: TextAlign.center,
                style: TextStyle(color: AppColors.inkSoft),
              ),
            ],
          ),
        ),
      );
}

/// Every question of the prepared test in one list: nothing is requested while answering.
class _TestView extends StatelessWidget {
  const _TestView({required this.state, required this.onSelect, required this.onSubmit});

  final PlacementViewState state;
  final void Function(String questionId, int index) onSelect;
  final VoidCallback onSubmit;

  @override
  Widget build(BuildContext context) {
    final total = state.questions.length;
    return Column(
      children: [
        Padding(
          padding: const EdgeInsets.fromLTRB(AppSpacing.xl, AppSpacing.md, AppSpacing.xl, 0),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text(
                PlacementStrings.progress(state.answered, total),
                style: const TextStyle(fontSize: 12, color: AppColors.inkSoft),
              ),
              const SizedBox(height: AppSpacing.xs),
              ClipRRect(
                borderRadius: BorderRadius.circular(AppRadius.md),
                child: LinearProgressIndicator(
                  value: total == 0 ? 0 : state.answered / total,
                  minHeight: 6,
                ),
              ),
            ],
          ),
        ),
        Expanded(
          child: ListView.builder(
            padding: const EdgeInsets.all(AppSpacing.xl),
            itemCount: total,
            itemBuilder: (context, i) => _QuestionCard(
              number: i + 1,
              question: state.questions[i],
              selected: state.answers[state.questions[i].id],
              enabled: !state.submitting,
              onSelect: (index) => onSelect(state.questions[i].id, index),
            ),
          ),
        ),
        Padding(
          padding: const EdgeInsets.all(AppSpacing.lg),
          child: Column(
            mainAxisSize: MainAxisSize.min,
            children: [
              if (state.error != null)
                Padding(
                  padding: const EdgeInsets.only(bottom: AppSpacing.sm),
                  child: Text(state.error!, style: const TextStyle(color: AppColors.danger)),
                ),
              FilledButton(
                onPressed: state.complete && !state.submitting ? onSubmit : null,
                child: Text(state.submitting
                    ? PlacementStrings.submitting
                    : state.complete
                        ? PlacementStrings.submit
                        : PlacementStrings.answerAll),
              ),
            ],
          ),
        ),
      ],
    );
  }
}

class _QuestionCard extends StatelessWidget {
  const _QuestionCard({
    required this.number,
    required this.question,
    required this.selected,
    required this.enabled,
    required this.onSelect,
  });

  final int number;
  final PlacementQuestion question;
  final int? selected;
  final bool enabled;
  final void Function(int) onSelect;

  @override
  Widget build(BuildContext context) => Padding(
        padding: const EdgeInsets.only(bottom: AppSpacing.lg),
        child: SurfaceCard(
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              if (question.concept.isNotEmpty)
                Text(
                  question.concept,
                  style: const TextStyle(
                      fontSize: 12, fontWeight: FontWeight.w700, color: AppColors.primary),
                ),
              const SizedBox(height: AppSpacing.xs),
              Text(
                '$number. ${question.stem}',
                style: const TextStyle(fontSize: 17, fontWeight: FontWeight.w700, height: 1.3),
              ),
              const SizedBox(height: AppSpacing.md),
              for (final (index, option) in question.options.indexed)
                Padding(
                  padding: const EdgeInsets.only(bottom: AppSpacing.sm),
                  child: _Option(
                    text: option,
                    selected: selected == index,
                    onTap: enabled ? () => onSelect(index) : null,
                  ),
                ),
            ],
          ),
        ),
      );
}

class _Option extends StatelessWidget {
  const _Option({required this.text, required this.selected, required this.onTap});

  final String text;
  final bool selected;
  final VoidCallback? onTap;

  @override
  Widget build(BuildContext context) => Material(
        color: selected ? AppColors.primarySoft : AppColors.surface,
        borderRadius: BorderRadius.circular(AppRadius.lg),
        child: InkWell(
          borderRadius: BorderRadius.circular(AppRadius.lg),
          onTap: onTap,
          child: Container(
            padding: const EdgeInsets.all(AppSpacing.md),
            decoration: BoxDecoration(
              borderRadius: BorderRadius.circular(AppRadius.lg),
              border: Border.all(
                color: selected ? AppColors.primary : AppColors.border,
                width: selected ? 2 : 1,
              ),
            ),
            child: Row(
              children: [
                Expanded(child: Text(text, style: const TextStyle(fontSize: 15))),
                if (selected) const Icon(Icons.check_circle_rounded, color: AppColors.primary),
              ],
            ),
          ),
        ),
      );
}

class _DoneView extends StatelessWidget {
  const _DoneView({required this.result, required this.onFinish});

  final PlacementResult? result;
  final VoidCallback onFinish;

  @override
  Widget build(BuildContext context) {
    final r = result;
    return ListView(
      padding: const EdgeInsets.all(AppSpacing.xl),
      children: [
        const Icon(Icons.check_circle_rounded, size: 64, color: AppColors.success),
        const SizedBox(height: AppSpacing.lg),
        const Text(
          AppStrings.placementDoneTitle,
          textAlign: TextAlign.center,
          style: TextStyle(fontSize: 24, fontWeight: FontWeight.w800),
        ),
        if (r != null) ...[
          const SizedBox(height: AppSpacing.sm),
          Text(
            '${PlacementStrings.resultTitle}: ${(r.level * 100).round()}%  ·  '
            '${PlacementStrings.score(r.correct, r.total)}',
            textAlign: TextAlign.center,
            style: const TextStyle(fontSize: 16, fontWeight: FontWeight.w600),
          ),
          const SizedBox(height: AppSpacing.lg),
          const Text(PlacementStrings.byTopic,
              style: TextStyle(fontSize: 15, fontWeight: FontWeight.w800)),
          const SizedBox(height: AppSpacing.sm),
          for (final c in r.concepts)
            Padding(
              padding: const EdgeInsets.only(bottom: AppSpacing.sm),
              child: Row(
                children: [
                  Expanded(child: Text(c.name, maxLines: 2, overflow: TextOverflow.ellipsis)),
                  const SizedBox(width: AppSpacing.sm),
                  Text(PlacementStrings.score(c.correct, c.total),
                      style: const TextStyle(color: AppColors.inkSoft)),
                ],
              ),
            ),
        ],
        const SizedBox(height: AppSpacing.md),
        const Text(
          PlacementStrings.levelHint,
          textAlign: TextAlign.center,
          style: TextStyle(color: AppColors.inkSoft),
        ),
        const SizedBox(height: AppSpacing.xl),
        FilledButton(onPressed: onFinish, child: const Text(AppStrings.placementBack)),
      ],
    );
  }
}
