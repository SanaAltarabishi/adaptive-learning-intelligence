import 'package:flutter/foundation.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import '../../features/admin/presentation/admin_dashboard_screen.dart';
import '../../features/auth/application/session_controller.dart';
import '../../features/auth/presentation/auth_status_screen.dart';
import '../../features/auth/presentation/login_screen.dart';
import '../../features/learning/presentation/course_list_screen.dart';
import '../../features/learning/presentation/quiz_screen.dart';
import '../../features/learning/presentation/stage_map_screen.dart';
import '../../features/learning/presentation/stage_screen.dart';
import '../logging/app_logger.dart';
import 'routes.dart';

final appRouterProvider = Provider<GoRouter>((ref) {
  final refresh = ValueNotifier<int>(0);
  ref.listen(sessionControllerProvider, (_, __) => refresh.value++);

  final router = GoRouter(
    initialLocation: Routes.splash,
    refreshListenable: refresh,
    debugLogDiagnostics: kDebugMode,
    redirect: (context, state) {
      final location = state.matchedLocation;
      final session = ref.read(sessionControllerProvider);

      String? go(String target) {
        if (location == target) return null;
        AppLog.d('Router', '$location -> $target');
        return target;
      }

      if (session.isLoading) return go(Routes.loading);
      if (session.hasError) return go(Routes.authError);

      final user = session.valueOrNull;
      if (user == null) return go(Routes.login);

      const entry = {Routes.splash, Routes.login, Routes.loading, Routes.authError};
      final home = user.isAdmin ? Routes.admin : Routes.student;
      if (entry.contains(location)) return go(home);
      if (user.isAdmin && location != Routes.admin) return go(Routes.admin);
      if (!user.isAdmin && location == Routes.admin) return go(Routes.student);
      return null;
    },
    routes: [
      GoRoute(path: Routes.splash, builder: (_, __) => const AuthLoadingScreen()),
      GoRoute(path: Routes.loading, builder: (_, __) => const AuthLoadingScreen()),
      GoRoute(path: Routes.login, builder: (_, __) => const LoginScreen()),
      GoRoute(path: Routes.authError, builder: (_, __) => const AuthErrorScreen()),
      GoRoute(path: Routes.student, builder: (_, __) => const CourseListScreen()),
      GoRoute(path: Routes.admin, builder: (_, __) => const AdminDashboardScreen()),
      GoRoute(
        path: '/courses/:courseId',
        builder: (_, state) =>
            StageMapScreen(courseId: state.pathParameters['courseId']!),
        routes: [
          GoRoute(
            path: 'stages/:conceptId',
            builder: (_, state) => StageScreen(
              courseId: state.pathParameters['courseId']!,
              conceptId: state.pathParameters['conceptId']!,
            ),
            routes: [
              GoRoute(
                path: 'quiz',
                builder: (_, state) => QuizScreen(
                  courseId: state.pathParameters['courseId']!,
                  conceptId: state.pathParameters['conceptId']!,
                ),
              ),
            ],
          ),
        ],
      ),
    ],
  );

  ref.onDispose(() {
    router.dispose();
    refresh.dispose();
  });
  return router;
});
