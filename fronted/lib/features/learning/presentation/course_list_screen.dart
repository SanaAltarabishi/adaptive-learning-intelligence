import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import '../../../core/constants/app_strings.dart';
import '../../../core/providers.dart';
import '../../../core/router/routes.dart';
import '../../../core/theme/app_colors.dart';
import '../../../core/theme/app_tokens.dart';
import '../../../core/widgets/async_value_view.dart';
import '../../../core/widgets/empty_state.dart';
import '../../../core/widgets/status_chip.dart';
import '../../../core/widgets/surface_card.dart';
import '../../auth/application/session_controller.dart';
import '../application/courses_provider.dart';
import '../domain/models.dart';
import 'stage_style.dart';

class CourseListScreen extends ConsumerWidget {
  const CourseListScreen({super.key});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final courses = ref.watch(coursesProvider);
    final email = ref.watch(supabaseClientProvider).auth.currentUser?.email ?? '';
    final initial = email.isEmpty ? '?' : email[0].toUpperCase();

    return Scaffold(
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
            data: (items) => ListView(
              physics: const AlwaysScrollableScrollPhysics(),
              padding: const EdgeInsets.all(AppSpacing.xl),
              children: [
                _Header(
                  email: email,
                  initial: initial,
                  onSignOut: () => _signOut(context, ref),
                ),
                const SizedBox(height: AppSpacing.xl),
                const Text(
                  AppStrings.yourCourses,
                  style: TextStyle(fontSize: 28, fontWeight: FontWeight.w800),
                ),
                const SizedBox(height: AppSpacing.lg),
                if (items.isEmpty)
                  const Padding(
                    padding: EdgeInsets.only(top: AppSpacing.xxl),
                    child: EmptyState(
                      icon: Icons.menu_book_rounded,
                      title: AppStrings.noCourses,
                      message: AppStrings.noCoursesHint,
                    ),
                  )
                else
                  for (var i = 0; i < items.length; i++)
                    Padding(
                      padding: const EdgeInsets.only(bottom: AppSpacing.md),
                      child: _CourseCard(
                        course: items[i],
                        index: i,
                        onTap: items[i].isReady
                            ? () => context.push(Routes.courseMap(items[i].id))
                            : null,
                      ),
                    ),
              ],
            ),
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
                fontWeight: FontWeight.w700,
                color: AppColors.primary,
              ),
            ),
          ),
          const SizedBox(width: AppSpacing.md),
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                const Text(
                  AppStrings.welcomeBack,
                  style: TextStyle(fontWeight: FontWeight.w700),
                ),
                if (email.isNotEmpty)
                  Text(
                    email,
                    overflow: TextOverflow.ellipsis,
                    style: const TextStyle(fontSize: 12, color: AppColors.inkSoft),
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
  const _CourseCard({required this.course, required this.index, this.onTap});

  final Course course;
  final int index;
  final VoidCallback? onTap;

  @override
  Widget build(BuildContext context) => SurfaceCard(
        onTap: onTap,
        child: Row(
          children: [
            Container(
              width: 52,
              height: 52,
              decoration: BoxDecoration(
                color: AppColors.tint(index),
                borderRadius: BorderRadius.circular(AppRadius.md),
              ),
              child: const Icon(Icons.auto_stories_rounded, color: AppColors.ink),
            ),
            const SizedBox(width: AppSpacing.lg),
            Expanded(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(
                    course.title,
                    style: const TextStyle(fontSize: 17, fontWeight: FontWeight.w700),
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
            if (onTap != null)
              const Icon(Icons.chevron_right_rounded, color: AppColors.inkFaint),
          ],
        ),
      );
}
