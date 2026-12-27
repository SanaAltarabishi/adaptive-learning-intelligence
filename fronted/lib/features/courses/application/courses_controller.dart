import 'dart:async';
import 'package:flutter/foundation.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import '../../../core/constants/app_strings.dart';
import '../../../core/errors/api_exception.dart';
import '../../../core/logging/app_logger.dart';
import '../../../core/providers.dart';
import '../../learning/application/courses_provider.dart';
import '../../learning/domain/models.dart';
import '../domain/course_status_info.dart';

/// Processing status of one course. Auto-polls every 4s while processing or job is active,
/// so the stat boxes update automatically without closing/reopening the sheet.
final courseStatusProvider =
    FutureProvider.autoDispose.family<CourseStatusInfo, String>(
  (ref, courseId) async {
    final info =
        await ref.watch(coursesRepositoryProvider).courseStatus(courseId);
    final activeJob = info.job != null &&
        (info.job!.status == 'queued' || info.job!.status == 'running');
    // Stage generation continues after the "process course" job is done, so the numbers keep
    // moving: refresh fast while something runs, slowly otherwise (only while a sheet watches).
    final busyNow = info.status == 'processing' || activeJob || info.working;
    // 8 s while the server works (it is busy embedding and generating: do not add load), 20 s once ready.
    final timer =
        Timer(Duration(seconds: busyNow ? 8 : 20), ref.invalidateSelf);
    ref.onDispose(timer.cancel);
    return info;
  },
);

/// The files of one of your courses.
final courseDocumentsProvider =
    FutureProvider.autoDispose.family<List<CourseDocument>, String>(
  (ref, courseId) => ref.watch(coursesRepositoryProvider).documents(courseId),
);

/// Title of the course being created right now (shown as a placeholder card in the list).
final pendingCourseTitleProvider = StateProvider<String?>((_) => null);

/// Courses the user deleted: hidden at once, before the server has finished deleting.
final hiddenCourseIdsProvider = StateProvider<Set<String>>((_) => const {});

enum UploadStatus { queued, uploading, done, failed }

@immutable
class UploadItem {
  const UploadItem({
    required this.id,
    required this.name,
    required this.bytes,
    this.status = UploadStatus.queued,
    this.error,
  });

  final int id;
  final String name;
  final List<int> bytes;
  final UploadStatus status;
  final String? error;

  UploadItem copyWith(
          {UploadStatus? status, String? error, bool clearError = false}) =>
      UploadItem(
        id: id,
        name: name,
        bytes: bytes,
        status: status ?? this.status,
        error: clearError ? null : (error ?? this.error),
      );
}

@immutable
class CoursesState {
  const CoursesState({
    this.busy = false,
    this.message,
    this.isError = false,
    this.nonce = 0,
    this.uploads = const {},
  });

  /// A short blocking action (create / delete file / reprocess) is running. Uploads do NOT
  /// set this: they run in the background and never lock the rest of the app.
  final bool busy;
  final String? message;
  final bool isError;
  final int nonce;

  /// Upload queue per course id.
  final Map<String, List<UploadItem>> uploads;

  List<UploadItem> uploadsFor(String courseId) => uploads[courseId] ?? const [];

  bool isUploading(String courseId) => uploadsFor(courseId).any((u) =>
      u.status == UploadStatus.queued || u.status == UploadStatus.uploading);

  CoursesState copyWith({
    bool? busy,
    String? message,
    bool? isError,
    int? nonce,
    Map<String, List<UploadItem>>? uploads,
    bool clearMessage = false,
  }) =>
      CoursesState(
        busy: busy ?? this.busy,
        message: clearMessage ? null : (message ?? this.message),
        isError: isError ?? this.isError,
        nonce: nonce ?? this.nonce,
        uploads: uploads ?? this.uploads,
      );
}

final coursesControllerProvider =
    NotifierProvider<CoursesController, CoursesState>(CoursesController.new);

class CoursesController extends Notifier<CoursesState> {
  static const _tag = 'Courses';

  @override
  CoursesState build() => const CoursesState();

  final _deleting = <String>{};
  final _draining = <String>{};
  var _nextUploadId = 0;

  Future<void> createCourse(String title) async {
    if (state.busy) return;
    ref.read(pendingCourseTitleProvider.notifier).state = title;
    try {
      await _run('create course', () async {
        await ref.read(coursesRepositoryProvider).createCourse(title);
        ref.invalidate(coursesProvider);
        await ref.read(coursesProvider.future).catchError((_) => <Course>[]);
        return AppStrings.courseCreated;
      });
    } finally {
      ref.read(pendingCourseTitleProvider.notifier).state = null;
    }
  }

  /// Deleting never waits for an upload or another action: the course disappears from the
  /// list at once, its queued uploads are dropped, and an already deleted (404) counts as
  /// success.
  Future<bool> deleteCourse(String courseId) async {
    _deleting.add(courseId);
    _setUploads(courseId, const []);
    final hidden = ref.read(hiddenCourseIdsProvider.notifier);
    hidden.update((ids) => {...ids, courseId});
    try {
      try {
        await ref.read(coursesRepositoryProvider).deleteCourse(courseId);
      } on ApiException catch (error) {
        if (error.kind != ApiErrorKind.notFound) rethrow;
      }
      ref.invalidate(coursesProvider);
      _say(AppStrings.courseDeleted);
      return true;
    } on ApiException catch (error) {
      AppLog.w(_tag, 'delete course failed', error: error.message);
      hidden.update((ids) => {...ids}..remove(courseId));
      _say(error.message, isError: true);
      return false;
    } finally {
      _deleting.remove(courseId);
    }
  }

//___________________________________________
  /* Picks files and queues them.
  Returns at once; the queue drains in the background,
  one file at a time, and a failed file never stops the others.
  Processing starts once, after the last file.
  */
  Future<void> uploadMaterial(String courseId) async {
    final documents = await ref.read(documentPickerProvider).pickMany();
    if (documents.isEmpty) return;
    final items = [
      for (final d in documents)
        UploadItem(id: _nextUploadId++, name: d.name, bytes: d.bytes),
    ];
    _setUploads(courseId, [...state.uploadsFor(courseId), ...items]);
    AppLog.i(_tag, 'queued ${items.length} files for course $courseId');
    unawaited(_drain(courseId));
  }

//___________________________________________
  Future<void> retryUpload(String courseId, int uploadId) async {
    _updateItem(courseId, uploadId,
        (u) => u.copyWith(status: UploadStatus.queued, clearError: true));
    unawaited(_drain(courseId));
  }
//___________________________________________
  Future<void> _drain(String courseId) async {
    if (!_draining.add(courseId)) return; // already draining this course
    final repository = ref.read(coursesRepositoryProvider);
    var uploadedAny = false;
    try {
      while (!_deleting.contains(courseId)) {
        final next = state
            .uploadsFor(courseId)
            .where((u) => u.status == UploadStatus.queued)
            .firstOrNull;
        if (next == null) break;
        _updateItem(courseId, next.id,
            (u) => u.copyWith(status: UploadStatus.uploading));
        try {
          await repository.uploadDocument(
            courseId,
            fileName: next.name,
            bytes: next.bytes,
            process: false,
          );
          _updateItem(
              courseId, next.id, (u) => u.copyWith(status: UploadStatus.done));
          uploadedAny = true;
        } on ApiException catch (error) {
          AppLog.w(_tag, 'upload ${next.name} failed', error: error.message);
          _updateItem(
              courseId,
              next.id,
              (u) => u.copyWith(
                  status: UploadStatus.failed, error: error.message));
        } on Object catch (error, stackTrace) {
          AppLog.e(_tag, 'upload ${next.name} crashed',
              error: error, stackTrace: stackTrace);
          _updateItem(
              courseId,
              next.id,
              (u) => u.copyWith(
                  status: UploadStatus.failed, error: AppStrings.errUnknown));
        }
        ref.invalidate(courseDocumentsProvider(courseId));
      }
      if (uploadedAny && !_deleting.contains(courseId)) {
        try {
          await repository.startProcessing(courseId);
          _say(AppStrings.uploadStarted(_doneCount(courseId)));
        } on ApiException catch (error) {
          _say(error.message, isError: true);
        }
        _refresh(courseId);
      }
    } finally {
      _draining.remove(courseId);
      // files added while the last one was finishing
      if (!_deleting.contains(courseId) &&
          state
              .uploadsFor(courseId)
              .any((u) => u.status == UploadStatus.queued)) {
        unawaited(_drain(courseId));
      }
    }
  }
//___________________________________________
  int _doneCount(String courseId) => state
      .uploadsFor(courseId)
      .where((u) => u.status == UploadStatus.done)
      .length;

  Future<void> deleteDocument(String courseId, String documentId) =>
      _run('delete file', () async {
        await ref
            .read(coursesRepositoryProvider)
            .deleteDocument(courseId, documentId);
        _refresh(courseId);
        return AppStrings.fileDeleted;
      });

  Future<void> reprocess(String courseId) => _run('reprocess', () async {
        await ref.read(coursesRepositoryProvider).reprocess(courseId);
        _refresh(courseId);
        return AppStrings.reprocessStarted;
      });

  void _refresh(String courseId) {
    ref.invalidate(coursesProvider);
    ref.invalidate(courseStatusProvider(courseId));
    ref.invalidate(courseDocumentsProvider(courseId));
  }

  void _setUploads(String courseId, List<UploadItem> items) {
    final next = {...state.uploads};
    if (items.isEmpty) {
      next.remove(courseId);
    } else {
      next[courseId] = items;
    }
    state = state.copyWith(uploads: next);
  }

  void _updateItem(
      String courseId, int id, UploadItem Function(UploadItem) change) {
    final items = state.uploadsFor(courseId);
    if (items.isEmpty) return;
    _setUploads(courseId, [for (final u in items) u.id == id ? change(u) : u]);
  }

  void _say(String message, {bool isError = false}) {
    state = state.copyWith(
        message: message, isError: isError, nonce: state.nonce + 1);
  }

  Future<void> _run(String name, Future<String?> Function() action) async {
    if (state.busy) return;
    state = state.copyWith(busy: true);
    try {
      final message = await action();
      state = state.copyWith(
          busy: false,
          message: message,
          clearMessage: message == null,
          isError: false,
          nonce: state.nonce + (message == null ? 0 : 1));
    } on ApiException catch (error) {
      AppLog.w(_tag, '$name failed', error: error.message);
      state = state.copyWith(
          busy: false,
          message: error.message,
          isError: true,
          nonce: state.nonce + 1);
    } on Object catch (error, stackTrace) {
      AppLog.e(_tag, '$name failed', error: error, stackTrace: stackTrace);
      state = state.copyWith(
          busy: false,
          message: AppStrings.errUnknown,
          isError: true,
          nonce: state.nonce + 1);
    }
  }
}
