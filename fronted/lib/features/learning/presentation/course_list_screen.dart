import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import '../../../core/constants/app_strings.dart';
import '../../../core/providers.dart';
import '../../../core/router/routes.dart';
import '../../../core/theme/app_colors.dart';
import '../../../core/theme/app_tokens.dart';
import '../../../core/widgets/async_value_view.dart';
import '../../../core/widgets/status_chip.dart';
import '../../../core/widgets/surface_card.dart';
import '../../auth/application/session_controller.dart';
import '../../courses/application/courses_controller.dart';
import '../../courses/presentation/course_manage_sheet.dart';
import '../application/courses_provider.dart';
import '../domain/models.dart';
import 'stage_style.dart';

/// Home: the user's OWN courses. Create one, upload files, then learn from it.
class CourseListScreen extends ConsumerWidget {
  const CourseListScreen({super.key});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    ref.listen<CoursesState>(coursesControllerProvider, (previous, next) {
      final message = next.message;
      if (message != null && next.nonce != previous?.nonce) {
        ScaffoldMessenger.of(context)
          ..hideCurrentSnackBar()
          ..showSnackBar(SnackBar(content: Text(message)));
      }
    });

    final courses = ref.watch(coursesProvider);
    final hidden = ref.watch(hiddenCourseIdsProvider);
    final pendingTitle = ref.watch(pendingCourseTitleProvider);
    final busy = ref.watch(coursesControllerProvider).busy;
    final email =
        ref.watch(supabaseClientProvider).auth.currentUser?.email ?? '';
    final initial = email.isEmpty ? '?' : email[0].toUpperCase();

    return Scaffold(
      floatingActionButton: FloatingActionButton.small(
        onPressed: busy ? null : () => _createCourse(context, ref),
        tooltip: AppStrings.newCourse,
        child: busy
            ? const SizedBox.square(
                dimension: 18,
                child: CircularProgressIndicator(strokeWidth: 2),
              )
            : const Icon(Icons.add_rounded),
      ),
      body: SafeArea(
        child: RefreshIndicator(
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
            data: (all) {
              final items = [
                for (final c in all)
                  if (!hidden.contains(c.id)) c
              ];
              return ListView(
                physics: const AlwaysScrollableScrollPhysics(),
                padding: const EdgeInsets.fromLTRB(
                  AppSpacing.xl,
                  AppSpacing.xl,
                  AppSpacing.xl,
                  96,
                ),
                children: [
                  _Header(
                    email: email,
                    initial: initial,
                    onSignOut: () => _signOut(context, ref),
                  ),
                  const SizedBox(height: AppSpacing.xl),
                  const Text(
                    AppStrings.myCourses,
                    style: TextStyle(fontSize: 28, fontWeight: FontWeight.w800),
                  ),
                  const SizedBox(height: AppSpacing.xs),
                  Text(
                    AppStrings.courseCount(items.length),
                    style: const TextStyle(color: AppColors.inkSoft),
                  ),
                  const SizedBox(height: AppSpacing.lg),
                  if (pendingTitle != null)
                    Padding(
                      padding: const EdgeInsets.only(bottom: AppSpacing.md),
                      child: _PendingCourseCard(title: pendingTitle),
                    ),
                  if (items.isEmpty && pendingTitle == null)
                    _EmptyCourses(
                        onCreate:
                            busy ? null : () => _createCourse(context, ref))
                  else
                    for (var i = 0; i < items.length; i++)
                      Padding(
                        padding: const EdgeInsets.only(bottom: AppSpacing.md),
                        child: _CourseCard(
                          course: items[i],
                          index: i,
                          onOpen: items[i].isReady
                              ? () =>
                                  context.push(Routes.courseMap(items[i].id))
                              : () => _manage(context, items[i]),
                          onManage: () => _manage(context, items[i]),
                        ),
                      ),
                ],
              );
            },
          ),
        ),
      ),
    );
  }

  Future<void> _createCourse(BuildContext context, WidgetRef ref) async {
    final title = await showDialog<String>(
      context: context,
      builder: (_) => const _CreateCourseDialog(),
    );
    if (title == null || title.isEmpty) return;
    await ref.read(coursesControllerProvider.notifier).createCourse(title);
  }

  void _manage(BuildContext context, Course course) =>
      showModalBottomSheet<void>(
        context: context,
        isScrollControlled: true,
        showDragHandle: true,
        backgroundColor: AppColors.surface,
        builder: (_) => CourseManageSheet(course: course),
      );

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
}

class _Header extends StatelessWidget {
  const _Header({
    required this.email,
    required this.initial,
    required this.onSignOut,
  });

  final String email;
  final String initial;
  final VoidCallback onSignOut;

  @override
  Widget build(BuildContext context) => Row(
        children: [
          CircleAvatar(
            radius: 22,
            backgroundColor: AppColors.primarySoft,
            child: Text(
              initial,
              style: const TextStyle(
                  fontWeight: FontWeight.w700, color: AppColors.primary),
            ),
          ),
          const SizedBox(width: AppSpacing.md),
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                const Text(AppStrings.welcomeBack,
                    style: TextStyle(fontWeight: FontWeight.w700)),
                if (email.isNotEmpty)
                  Text(
                    email,
                    overflow: TextOverflow.ellipsis,
                    style:
                        const TextStyle(fontSize: 12, color: AppColors.inkSoft),
                  ),
              ],
            ),
          ),
          IconButton(
            tooltip: AppStrings.signOut,
            onPressed: onSignOut,
            icon: const Icon(Icons.logout_rounded),
          ),
        ],
      );
}

class _CourseCard extends StatelessWidget {
  const _CourseCard({
    required this.course,
    required this.index,
    required this.onOpen,
    required this.onManage,
  });

  final Course course;
  final int index;
  final VoidCallback onOpen;
  final VoidCallback onManage;

  @override
  Widget build(BuildContext context) => SurfaceCard(
        onTap: onOpen,
        child: Row(
          children: [
            Container(
              width: 52,
              height: 52,
              decoration: BoxDecoration(
                color: AppColors.tint(index),
                borderRadius: BorderRadius.circular(AppRadius.md),
              ),
              child:
                  const Icon(Icons.auto_stories_rounded, color: AppColors.ink),
            ),
            const SizedBox(width: AppSpacing.lg),
            Expanded(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(
                    course.title,
                    style: const TextStyle(
                        fontSize: 17, fontWeight: FontWeight.w700),
                  ),
                  const SizedBox(height: AppSpacing.sm),
                  Wrap(
                    spacing: AppSpacing.sm,
                    runSpacing: AppSpacing.xs,
                    crossAxisAlignment: WrapCrossAlignment.center,
                    children: [
                      StatusChip(
                        label: course.status.label,
                        color: course.status.color,
                        icon: course.status.icon,
                      ),
                      Text(
                        AppStrings.fileCount(course.documents),
                        style: const TextStyle(
                            fontSize: 12, color: AppColors.inkSoft),
                      ),
                    ],
                  ),
                ],
              ),
            ),
            IconButton(
              tooltip: AppStrings.manageCourse,
              onPressed: onManage,
              icon: const Icon(Icons.tune_rounded, color: AppColors.inkSoft),
            ),
          ],
        ),
      );
}

/// Shown at the top of the list while a new course is being created.
class _PendingCourseCard extends StatelessWidget {
  const _PendingCourseCard({required this.title});

  final String title;

  @override
  Widget build(BuildContext context) => SurfaceCard(
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text(title,
                style:
                    const TextStyle(fontSize: 17, fontWeight: FontWeight.w700)),
            const SizedBox(height: AppSpacing.xs),
            const Text(AppStrings.creatingCourse,
                style: TextStyle(color: AppColors.inkSoft)),
            const SizedBox(height: AppSpacing.md),
            ClipRRect(
              borderRadius: BorderRadius.circular(AppRadius.sm),
              child: const LinearProgressIndicator(minHeight: 6),
            ),
          ],
        ),
      );
}

/// First-run screen: what the app does in three steps and one clear action.
class _EmptyCourses extends StatelessWidget {
  const _EmptyCourses({required this.onCreate});

  final VoidCallback? onCreate;

  @override
  Widget build(BuildContext context) => Padding(
        padding: const EdgeInsets.only(top: AppSpacing.xl),
        child: Column(
          children: [
            Container(
              width: 104,
              height: 104,
              decoration: const BoxDecoration(
                color: AppColors.primarySoft,
                shape: BoxShape.circle,
              ),
              child: const Icon(Icons.auto_stories_rounded,
                  size: 52, color: AppColors.primary),
            ),
            const SizedBox(height: AppSpacing.lg),
            const Text(
              AppStrings.emptyCoursesTitle,
              textAlign: TextAlign.center,
              style: TextStyle(fontSize: 22, fontWeight: FontWeight.w800),
            ),
            const SizedBox(height: AppSpacing.xs),
            const Text(
              AppStrings.noCoursesHint,
              textAlign: TextAlign.center,
              style: TextStyle(color: AppColors.inkSoft),
            ),
            const SizedBox(height: AppSpacing.xl),
            const _Step(
                number: 1,
                icon: Icons.upload_file_rounded,
                text: AppStrings.emptyStep1),
            const _Step(
                number: 2,
                icon: Icons.tune_rounded,
                text: AppStrings.emptyStep2),
            const _Step(
                number: 3,
                icon: Icons.school_rounded,
                text: AppStrings.emptyStep3),
            const SizedBox(height: AppSpacing.xl),
            FilledButton.icon(
              style: FilledButton.styleFrom(minimumSize: const Size(220, 48)),
              onPressed: onCreate,
              icon: const Icon(Icons.add_rounded),
              label: const Text(AppStrings.emptyCoursesCta),
            ),
          ],
        ),
      );
}

class _Step extends StatelessWidget {
  const _Step({required this.number, required this.icon, required this.text});

  final int number;
  final IconData icon;
  final String text;

  @override
  Widget build(BuildContext context) => Padding(
        padding: const EdgeInsets.only(bottom: AppSpacing.sm),
        child: SurfaceCard(
          child: Row(
            children: [
              CircleAvatar(
                radius: 15,
                backgroundColor: AppColors.primarySoft,
                child: Text('$number',
                    style: const TextStyle(
                        fontWeight: FontWeight.w800, color: AppColors.primary)),
              ),
              const SizedBox(width: AppSpacing.md),
              Expanded(
                  child: Text(text,
                      style: const TextStyle(fontWeight: FontWeight.w600))),
              Icon(icon, color: AppColors.inkSoft),
            ],
          ),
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
          decoration:
              const InputDecoration(labelText: AppStrings.courseTitleLabel),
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
