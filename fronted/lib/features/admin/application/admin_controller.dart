import 'package:flutter/foundation.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../../core/constants/app_strings.dart';
import '../../../core/errors/api_exception.dart';
import '../../../core/logging/app_logger.dart';
import '../../../core/providers.dart';
import '../../learning/application/courses_provider.dart';
import '../domain/course_status_info.dart';

/// Processing status of one course, for the admin sheet.
final adminCourseStatusProvider =
    FutureProvider.autoDispose.family<CourseStatusInfo, String>(
  (ref, courseId) => ref.watch(adminRepositoryProvider).courseStatus(courseId),
);

@immutable
class AdminState {
  const AdminState({
    this.busy = false,
    this.progress,
    this.message,
    this.isError = false,
    this.nonce = 0,
  });

  final bool busy;

  /// Live text while an action runs, e.g. "Uploading 3 of 16: loops.html".
  final String? progress;

  /// One-shot feedback for a snackbar. A new [nonce] means "show it again".
  final String? message;
  final bool isError;
  final int nonce;
}

final adminControllerProvider =
    NotifierProvider<AdminController, AdminState>(AdminController.new);

class AdminController extends Notifier<AdminState> {
  static const _tag = 'Admin';

  @override
  AdminState build() => const AdminState();

  Future<void> createCourse(String title) => _run(
        'create course',
        () async {
          await ref.read(adminRepositoryProvider).createCourse(title);
          ref.invalidate(coursesProvider);
          return AppStrings.courseCreated;
        },
      );

  /// Pick any number of files, upload them one by one without triggering processing,
  /// then start ONE processing run, so the roadmap is built from the whole material.
  Future<void> uploadMaterial(String courseId) => _run(
        'upload material',
        () async {
          final documents = await ref.read(documentPickerProvider).pickMany();
          if (documents.isEmpty) return null;

          final repository = ref.read(adminRepositoryProvider);
          AppLog.i(_tag, 'uploading ${documents.length} file(s) to course $courseId');

          for (final (index, document) in documents.indexed) {
            _progress(AppStrings.uploadingProgress(
                index + 1, documents.length, document.name));
            try {
              await repository.uploadDocument(
                courseId,
                fileName: document.name,
                bytes: document.bytes,
                process: false,
              );
            } on ApiException catch (error) {
              throw ApiException(
                AppStrings.uploadFileFailed(document.name, error.message),
                kind: error.kind,
                statusCode: error.statusCode,
                detail: error.detail,
              );
            }
          }

          _progress(AppStrings.startingProcessing);
          await repository.startProcessing(courseId);
          ref.invalidate(coursesProvider);
          ref.invalidate(adminCourseStatusProvider(courseId));
          return AppStrings.uploadStarted(documents.length);
        },
      );

  Future<void> reprocess(String courseId) => _run(
        'reprocess',
        () async {
          await ref.read(adminRepositoryProvider).reprocess(courseId);
          ref.invalidate(coursesProvider);
          ref.invalidate(adminCourseStatusProvider(courseId));
          return AppStrings.reprocessStarted;
        },
      );

  void _progress(String text) =>
      state = AdminState(busy: true, progress: text, nonce: state.nonce);

  /// Runs one admin action: blocks double taps, turns any failure into a message.
  /// The action returns the success message, or null when nothing should be shown.
  Future<void> _run(String name, Future<String?> Function() action) async {
    if (state.busy) return;
    state = AdminState(nonce: state.nonce, busy: true);
    try {
      final message = await action();
      state = AdminState(
        nonce: message == null ? state.nonce : state.nonce + 1,
        message: message,
      );
    } on ApiException catch (error) {
      AppLog.w(_tag, '$name failed: ${error.message}');
      state = AdminState(nonce: state.nonce + 1, message: error.message, isError: true);
    } on Object catch (error, stackTrace) {
      AppLog.e(_tag, '$name failed', error: error, stackTrace: stackTrace);
      state = AdminState(
        nonce: state.nonce + 1,
        message: AppStrings.errUnknown,
        isError: true,
      );
    }
  }
}
