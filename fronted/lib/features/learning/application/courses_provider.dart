import 'dart:async';

import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../../core/providers.dart';
import '../../auth/application/session_controller.dart';
import '../domain/models.dart';

/// Scoped to the active signed-in user id so logout/account-switch clears cached courses.
final coursesProvider = FutureProvider.autoDispose<List<Course>>((ref) async {
  final userId = ref.watch(sessionControllerProvider.select((s) => s.valueOrNull?.id));
  if (userId == null) return const [];
  final courses = await ref.watch(learningRepositoryProvider).courses();
  if (courses.any((c) => c.status == CourseStatus.processing)) {
    final timer = Timer(const Duration(seconds: 15), ref.invalidateSelf);
    ref.onDispose(timer.cancel);
  }
  return courses;
});

final placementStatusProvider =
    FutureProvider.autoDispose.family<PlacementStatus, String>(
  (ref, courseId) {
    final userId = ref.watch(sessionControllerProvider.select((s) => s.valueOrNull?.id));
    if (userId == null) return const PlacementStatus(state: PlacementState.unavailable);
    return ref.watch(learningRepositoryProvider).placementStatus(courseId);
  },
);
