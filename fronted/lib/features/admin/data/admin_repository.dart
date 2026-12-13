import '../../../core/networking/api_client.dart';
import '../domain/course_status_info.dart';

class AdminRepository {
  const AdminRepository(this._api);

  final ApiClient _api;

  static String _id(String value) => Uri.encodeComponent(value);

  Future<String> createCourse(String title) async {
    final json = await _api.post('/admin/courses', {'title': title})
        as Map<String, dynamic>;
    return json['id'] as String;
  }

  Future<CourseStatusInfo> courseStatus(String courseId) async =>
      CourseStatusInfo.fromJson(
        await _api.get('/admin/courses/${_id(courseId)}/status')
            as Map<String, dynamic>,
      );

  /// [process] = false stores and indexes the file but does not start course
  /// processing, so many files can be uploaded before one processing run.
  Future<void> uploadDocument(
    String courseId, {
    required String fileName,
    required List<int> bytes,
    bool process = true,
  }) async {
    await _api.postMultipart(
      '/admin/documents',
      fields: {'course_id': courseId, 'process': process.toString()},
      fileName: fileName,
      bytes: bytes,
    );
  }

  Future<void> startProcessing(String courseId) async {
    await _api.post('/admin/courses/${_id(courseId)}/process');
  }

  Future<void> reprocess(String courseId) async {
    await _api.post('/admin/courses/${_id(courseId)}/reprocess');
  }
}
