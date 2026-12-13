import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../../core/constants/app_strings.dart';
import '../../../core/theme/app_colors.dart';
import '../../../core/theme/app_tokens.dart';
import '../../../core/widgets/async_value_view.dart';
import '../../../core/widgets/surface_card.dart';
import '../../learning/domain/models.dart';
import '../application/admin_controller.dart';
import '../domain/course_status_info.dart';

/// Bottom sheet with live processing numbers for one course and its admin actions.
class CourseAdminSheet extends ConsumerWidget {
  const CourseAdminSheet({super.key, required this.course});

  final Course course;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final status = ref.watch(adminCourseStatusProvider(course.id));
    final admin = ref.watch(adminControllerProvider);
    final controller = ref.read(adminControllerProvider.notifier);

    return Padding(
      padding: const EdgeInsets.fromLTRB(
        AppSpacing.xl,
        0,
        AppSpacing.xl,
        AppSpacing.xl,
      ),
      child: Column(
        mainAxisSize: MainAxisSize.min,
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            children: [
              Expanded(
                child: Text(
                  course.title,
                  style: const TextStyle(fontSize: 20, fontWeight: FontWeight.w800),
                ),
              ),
              IconButton(
                tooltip: AppStrings.refresh,
                onPressed: () => ref.invalidate(adminCourseStatusProvider(course.id)),
                icon: const Icon(Icons.refresh_rounded),
              ),
            ],
          ),
          const SizedBox(height: AppSpacing.md),
          AsyncValueView<CourseStatusInfo>(
            value: status,
            onRetry: () => ref.invalidate(adminCourseStatusProvider(course.id)),
            data: (info) => _Stats(info: info),
          ),
          const SizedBox(height: AppSpacing.xl),
          if (admin.busy && admin.progress != null)
            Padding(
              padding: const EdgeInsets.only(bottom: AppSpacing.md),
              child: Text(
                admin.progress!,
                style: const TextStyle(color: AppColors.inkSoft),
              ),
            ),
          FilledButton.icon(
            onPressed: admin.busy ? null : () => controller.uploadMaterial(course.id),
            icon: admin.busy
                ? const SizedBox.square(
                    dimension: 18,
                    child: CircularProgressIndicator(strokeWidth: 2, color: Colors.white),
                  )
                : const Icon(Icons.upload_file_rounded),
            label: const Text(AppStrings.uploadMaterial),
          ),
          const SizedBox(height: AppSpacing.sm),
          OutlinedButton.icon(
            onPressed: admin.busy ? null : () => _confirmReprocess(context, controller),
            icon: const Icon(Icons.autorenew_rounded),
            label: const Text(AppStrings.reprocess),
          ),
        ],
      ),
    );
  }

  Future<void> _confirmReprocess(
    BuildContext context,
    AdminController controller,
  ) async {
    final confirmed = await showDialog<bool>(
      context: context,
      builder: (dialogContext) => AlertDialog(
        title: const Text(AppStrings.reprocessTitle),
        content: const Text(AppStrings.reprocessBody),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(dialogContext, false),
            child: const Text(AppStrings.cancel),
          ),
          FilledButton(
            style: FilledButton.styleFrom(minimumSize: const Size(110, 44)),
            onPressed: () => Navigator.pop(dialogContext, true),
            child: const Text(AppStrings.confirm),
          ),
        ],
      ),
    );
    if (confirmed == true) await controller.reprocess(course.id);
  }
}

class _Stats extends StatelessWidget {
  const _Stats({required this.info});

  final CourseStatusInfo info;

  @override
  Widget build(BuildContext context) {
    final job = info.job;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Row(
          children: [
            Expanded(child: _Stat(label: AppStrings.statConcepts, value: info.concepts)),
            const SizedBox(width: AppSpacing.sm),
            Expanded(
              child: _Stat(
                label: AppStrings.statActiveQuestions,
                value: info.activeQuestions,
              ),
            ),
            const SizedBox(width: AppSpacing.sm),
            Expanded(
              child: _Stat(
                label: AppStrings.statRejectedQuestions,
                value: info.rejectedQuestions,
              ),
            ),
          ],
        ),
        const SizedBox(height: AppSpacing.md),
        Text(
          '${AppStrings.lastJob}: '
          '${job == null ? AppStrings.noJob : AppStrings.jobSummary(job.status, job.attempts)}',
          style: const TextStyle(color: AppColors.inkSoft),
        ),
        if (job?.lastError != null)
          Padding(
            padding: const EdgeInsets.only(top: AppSpacing.xs),
            child: SelectableText(
              job!.lastError!,
              style: const TextStyle(fontSize: 12, color: AppColors.danger),
            ),
          ),
        if (info.detail != null && info.detail!.isNotEmpty)
          Padding(
            padding: const EdgeInsets.only(top: AppSpacing.xs),
            child: SelectableText(
              info.detail!,
              style: const TextStyle(fontSize: 12, color: AppColors.inkSoft),
            ),
          ),
      ],
    );
  }
}

class _Stat extends StatelessWidget {
  const _Stat({required this.label, required this.value});

  final String label;
  final int value;

  @override
  Widget build(BuildContext context) => SurfaceCard(
        padding: const EdgeInsets.all(AppSpacing.md),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text(
              '$value',
              style: const TextStyle(fontSize: 24, fontWeight: FontWeight.w800),
            ),
            const SizedBox(height: AppSpacing.xs),
            Text(
              label,
              style: const TextStyle(fontSize: 12, color: AppColors.inkSoft),
            ),
          ],
        ),
      );
}
