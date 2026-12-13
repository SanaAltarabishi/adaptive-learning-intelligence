import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../../core/constants/app_strings.dart';
import '../../../core/theme/app_colors.dart';
import '../../../core/theme/app_tokens.dart';
import '../../../core/widgets/async_value_view.dart';
import '../../../core/widgets/empty_state.dart';
import '../../../core/widgets/status_chip.dart';
import '../../../core/widgets/surface_card.dart';
import '../../auth/application/session_controller.dart';
import '../../learning/application/courses_provider.dart';
import '../../learning/domain/models.dart';
import '../../learning/presentation/stage_style.dart';
import '../application/admin_controller.dart';
import 'course_admin_sheet.dart';

class AdminDashboardScreen extends ConsumerWidget {
  const AdminDashboardScreen({super.key});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    ref.listen<AdminState>(adminControllerProvider, (previous, next) {
      final message = next.message;
      if (message != null && next.nonce != previous?.nonce) {
        ScaffoldMessenger.of(context)
          ..hideCurrentSnackBar()
          ..showSnackBar(SnackBar(content: Text(message)));
      }
    });

    final courses = ref.watch(coursesProvider);
    final admin = ref.watch(adminControllerProvider);

    return Scaffold(
      appBar: AppBar(
        title: const Text(AppStrings.adminDashboard),
        actions: [
          IconButton(
            tooltip: AppStrings.signOut,
            onPressed: () => _signOut(context, ref),
            icon: const Icon(Icons.logout_rounded),
          ),
        ],
      ),
      floatingActionButton: FloatingActionButton.extended(
        onPressed: admin.busy ? null : () => _createCourse(context, ref),
        icon: admin.busy
            ? const SizedBox.square(
                dimension: 18,
                child: CircularProgressIndicator(strokeWidth: 2),
              )
            : const Icon(Icons.add_rounded),
        label: const Text(AppStrings.newCourse),
      ),
      body: RefreshIndicator(
        onRefresh: () async {
          try {
            ref.invalidate(coursesProvider);
            await ref.read(coursesProvider.future);
          } on Object {
            // The provider keeps the error; the list shows it.
          }
        },
        child: AsyncValueView<List<Course>>(
          value: courses,
          onRetry: () => ref.invalidate(coursesProvider),
          data: (items) => items.isEmpty
              ? const EmptyState(
                  icon: Icons.library_books_outlined,
                  title: AppStrings.noCourses,
                )
              : ListView(
                  physics: const AlwaysScrollableScrollPhysics(),
                  padding: const EdgeInsets.fromLTRB(
                    AppSpacing.xl,
                    AppSpacing.sm,
                    AppSpacing.xl,
                    96,
                  ),
                  children: [
                    const Text(
                      AppStrings.adminCourses,
                      style: TextStyle(fontSize: 28, fontWeight: FontWeight.w800),
                    ),
                    const SizedBox(height: AppSpacing.xs),
                    Text(
                      AppStrings.courseCount(items.length),
                      style: const TextStyle(color: AppColors.inkSoft),
                    ),
                    const SizedBox(height: AppSpacing.lg),
                    for (var i = 0; i < items.length; i++)
                      Padding(
                        padding: const EdgeInsets.only(bottom: AppSpacing.md),
                        child: _AdminCourseCard(
                          course: items[i],
                          index: i,
                          onTap: () => _openCourse(context, items[i]),
                        ),
                      ),
                  ],
                ),
        ),
      ),
    );
  }

  Future<void> _signOut(BuildContext context, WidgetRef ref) async {
    try {
      await ref.read(sessionControllerProvider.notifier).signOut();
    } on Object {
      if (context.mounted) {
        ScaffoldMessenger.of(context)
            .showSnackBar(const SnackBar(content: Text(AppStrings.errSignOut)));
      }
    }
  }

  Future<void> _createCourse(BuildContext context, WidgetRef ref) async {
    final title = await showDialog<String>(
      context: context,
      builder: (_) => const _CreateCourseDialog(),
    );
    if (title == null || title.isEmpty) return;
    await ref.read(adminControllerProvider.notifier).createCourse(title);
  }

  void _openCourse(BuildContext context, Course course) =>
      showModalBottomSheet<void>(
        context: context,
        isScrollControlled: true,
        showDragHandle: true,
        backgroundColor: AppColors.surface,
        builder: (_) => CourseAdminSheet(course: course),
      );
}

class _AdminCourseCard extends StatelessWidget {
  const _AdminCourseCard({
    required this.course,
    required this.index,
    required this.onTap,
  });

  final Course course;
  final int index;
  final VoidCallback onTap;

  @override
  Widget build(BuildContext context) => SurfaceCard(
        onTap: onTap,
        child: Row(
          children: [
            Container(
              width: 48,
              height: 48,
              decoration: BoxDecoration(
                color: AppColors.tint(index),
                borderRadius: BorderRadius.circular(AppRadius.md),
              ),
              child: const Icon(Icons.library_books_rounded, color: AppColors.ink),
            ),
            const SizedBox(width: AppSpacing.lg),
            Expanded(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(
                    course.title,
                    style: const TextStyle(fontSize: 16, fontWeight: FontWeight.w700),
                  ),
                  const SizedBox(height: AppSpacing.sm),
                  StatusChip(
                    label: course.status.label,
                    color: course.status.color,
                    icon: course.status.icon,
                  ),
                ],
              ),
            ),
            const Icon(Icons.chevron_right_rounded, color: AppColors.inkFaint),
          ],
        ),
      );
}

/// Owns a TextEditingController (lifecycle only, no setState).
class _CreateCourseDialog extends StatefulWidget {
  const _CreateCourseDialog();

  @override
  State<_CreateCourseDialog> createState() => _CreateCourseDialogState();
}

class _CreateCourseDialogState extends State<_CreateCourseDialog> {
  final _title = TextEditingController();

  @override
  void dispose() {
    _title.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) => AlertDialog(
        title: const Text(AppStrings.newCourse),
        content: TextField(
          controller: _title,
          autofocus: true,
          maxLength: 200,
          decoration: const InputDecoration(labelText: AppStrings.courseTitleLabel),
          onSubmitted: (value) => Navigator.pop(context, value.trim()),
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(context),
            child: const Text(AppStrings.cancel),
          ),
          FilledButton(
            style: FilledButton.styleFrom(minimumSize: const Size(110, 44)),
            onPressed: () => Navigator.pop(context, _title.text.trim()),
            child: const Text(AppStrings.create),
          ),
        ],
      );
}
