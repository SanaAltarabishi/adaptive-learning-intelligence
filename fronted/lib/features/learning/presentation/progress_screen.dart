import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import '../../../core/constants/app_strings.dart';
import '../../../core/providers.dart';
import '../../../core/theme/app_colors.dart';
import '../../../core/theme/app_tokens.dart';
import '../../../core/widgets/async_value_view.dart';
import '../../../core/widgets/empty_state.dart';
import '../../../core/widgets/status_chip.dart';
import '../../../core/widgets/surface_card.dart';
import '../domain/models.dart';

final courseProfileProvider =
    FutureProvider.autoDispose.family<CourseProfile, String>(
  (ref, courseId) => ref.watch(learningRepositoryProvider).courseProfile(courseId),
);

/// Student Progress & Attempt History dashboard (Notebook-inspired).
class ProgressScreen extends ConsumerWidget {
  const ProgressScreen({super.key, required this.courseId});

  final String courseId;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final profile = ref.watch(courseProfileProvider(courseId));

    return Scaffold(
      appBar: AppBar(title: const Text(AppStrings.progressTitle)),
      body: RefreshIndicator(
        onRefresh: () async {
          ref.invalidate(courseProfileProvider(courseId));
          await ref.read(courseProfileProvider(courseId).future);
        },
        child: AsyncValueView<CourseProfile>(
          value: profile,
          onRetry: () => ref.invalidate(courseProfileProvider(courseId)),
          data: (data) => data.totalAttempts == 0
              ? ListView(
                  physics: const AlwaysScrollableScrollPhysics(),
                  children: const [
                    SizedBox(height: 80),
                    EmptyState(
                      icon: Icons.bar_chart_rounded,
                      title: AppStrings.noAttemptsYet,
                    ),
                  ],
                )
              : ListView(
                  physics: const AlwaysScrollableScrollPhysics(),
                  padding: const EdgeInsets.all(AppSpacing.xl),
                  children: [
                    _TilesRow(profile: data),
                    const SizedBox(height: AppSpacing.lg),
                    SurfaceCard(
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          const Text(
                            AppStrings.weakAreasTitle,
                            style: TextStyle(fontSize: 16, fontWeight: FontWeight.w800),
                          ),
                          const SizedBox(height: AppSpacing.sm),
                          if (data.weakConcepts.isEmpty)
                            const StatusChip(
                              label: AppStrings.noWeakAreas,
                              color: AppColors.success,
                            )
                          else
                            Wrap(
                              spacing: AppSpacing.sm,
                              runSpacing: AppSpacing.xs,
                              children: [
                                for (final name in data.weakConcepts)
                                  StatusChip(label: name, color: AppColors.danger),
                              ],
                            ),
                        ],
                      ),
                    ),
                    const SizedBox(height: AppSpacing.lg),
                    SurfaceCard(
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          const Text(
                            AppStrings.skillMasteryTitle,
                            style: TextStyle(fontSize: 16, fontWeight: FontWeight.w800),
                          ),
                          const SizedBox(height: AppSpacing.md),
                          for (final c in data.concepts.where((x) => x.attempts > 0 || x.mastered))
                            Padding(
                              padding: const EdgeInsets.only(bottom: AppSpacing.md),
                              child: Column(
                                crossAxisAlignment: CrossAxisAlignment.start,
                                children: [
                                  Row(
                                    children: [
                                      Expanded(
                                        child: Text(
                                          c.name,
                                          style: const TextStyle(fontWeight: FontWeight.w600),
                                        ),
                                      ),
                                      Text(
                                        '${(c.pKnown * 100).round()}% (${c.attempts})',
                                        style: const TextStyle(
                                          fontSize: 12,
                                          color: AppColors.inkSoft,
                                        ),
                                      ),
                                    ],
                                  ),
                                  const SizedBox(height: 4),
                                  ClipRRect(
                                    borderRadius: BorderRadius.circular(AppRadius.pill),
                                    child: LinearProgressIndicator(
                                      value: c.pKnown.clamp(0.0, 1.0),
                                      minHeight: 7,
                                      color: c.mastered ? AppColors.success : AppColors.primary,
                                      backgroundColor: AppColors.border,
                                    ),
                                  ),
                                ],
                              ),
                            ),
                        ],
                      ),
                    ),
                    const SizedBox(height: AppSpacing.lg),
                    const Text(
                      AppStrings.attemptHistoryTitle,
                      style: TextStyle(fontSize: 16, fontWeight: FontWeight.w800),
                    ),
                    const SizedBox(height: AppSpacing.sm),
                    for (final item in data.history)
                      Padding(
                        padding: const EdgeInsets.only(bottom: AppSpacing.sm),
                        child: SurfaceCard(
                          padding: const EdgeInsets.all(AppSpacing.md),
                          color: item.correct
                              ? const Color(0xFFF6FEF9)
                              : const Color(0xFFFFFBFA),
                          child: Row(
                            children: [
                              Icon(
                                item.correct
                                    ? Icons.check_circle_rounded
                                    : Icons.cancel_rounded,
                                color: item.correct ? AppColors.success : AppColors.danger,
                              ),
                              const SizedBox(width: AppSpacing.md),
                              Expanded(
                                child: Column(
                                  crossAxisAlignment: CrossAxisAlignment.start,
                                  children: [
                                    Text(
                                      item.conceptName,
                                      style: const TextStyle(fontWeight: FontWeight.w700),
                                    ),
                                    if (item.pBefore != null && item.pAfter != null)
                                      Text(
                                        '${(item.pBefore! * 100).round()}% -> ${(item.pAfter! * 100).round()}%',
                                        style: const TextStyle(
                                          fontSize: 12,
                                          color: AppColors.inkSoft,
                                        ),
                                      ),
                                  ],
                                ),
                              ),
                              Text(
                                '${item.createdAt.hour.toString().padLeft(2, '0')}:${item.createdAt.minute.toString().padLeft(2, '0')}',
                                style: const TextStyle(
                                  fontSize: 12,
                                  color: AppColors.inkFaint,
                                ),
                              ),
                            ],
                          ),
                        ),
                      ),
                  ],
                ),
        ),
      ),
    );
  }
}

class _TilesRow extends StatelessWidget {
  const _TilesRow({required this.profile});

  final CourseProfile profile;

  @override
  Widget build(BuildContext context) => GridView.count(
        shrinkWrap: true,
        physics: const NeverScrollableScrollPhysics(),
        crossAxisCount: 2,
        mainAxisSpacing: AppSpacing.sm,
        crossAxisSpacing: AppSpacing.sm,
        childAspectRatio: 2.0,
        children: [
          _MetricTile(label: AppStrings.statAnswers, value: '${profile.totalAttempts}', color: AppColors.info),
          _MetricTile(label: AppStrings.statCorrect, value: '${profile.correctAttempts}', color: AppColors.success),
          _MetricTile(label: AppStrings.statAccuracy, value: '${(profile.accuracy * 100).round()}%', color: AppColors.primary),
          _MetricTile(label: AppStrings.statStreak, value: '${profile.currentStreak}', color: AppColors.warning),
        ],
      );
}

class _MetricTile extends StatelessWidget {
  const _MetricTile({
    required this.label,
    required this.value,
    required this.color,
  });

  final String label;
  final String value;
  final Color color;

  @override
  Widget build(BuildContext context) => SurfaceCard(
        padding: const EdgeInsets.all(AppSpacing.md),
        borderColor: color.withAlpha(80),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          mainAxisAlignment: MainAxisAlignment.center,
          children: [
            Text(value, style: TextStyle(fontSize: 22, fontWeight: FontWeight.w800, color: color)),
            Text(label, style: const TextStyle(fontSize: 12, color: AppColors.inkSoft)),
          ],
        ),
      );
}
