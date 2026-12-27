import '../../../core/networking/api_client.dart';
import '../../learning/domain/models.dart';
import '../domain/course_status_info.dart';

// Everything a user does with their OWN courses and files. The backend only ever answers for courses the signed-in user owns (anything else is a 404).
class CoursesRepository {
  const CoursesRepository(this._api);

  final ApiClient _api;

  static String _id(String value) => Uri.encodeComponent(value);

  Future<String> createCourse(String title) async {
    final json =
        await _api.post('/courses', {'title': title}) as Map<String, dynamic>;
    return json['id'] as String;
  }

  Future<void> deleteCourse(String courseId) async {
    // Deleting cascades through chunks and questions: allow more than the default 30 s.
    await _api.delete('/courses/${_id(courseId)}',
        timeout: const Duration(seconds: 120));
  }

  Future<CourseStatusInfo> courseStatus(String courseId) async =>
      CourseStatusInfo.fromJson(
        await _api.get('/courses/${_id(courseId)}/status')
            as Map<String, dynamic>,
      );

  Future<List<CourseDocument>> documents(String courseId) async {
    final json = await _api.get('/courses/${_id(courseId)}/documents') as List;
    return json
        .map((item) => CourseDocument.fromJson(item as Map<String, dynamic>))
        .toList();
  }

//___________________________________________
  // [process] = false stores and indexes the file but does not start course processing, so many files can be uploaded before one processing run.
  Future<void> uploadDocument(
    String courseId, {
    required String fileName,
    required List<int> bytes,
    bool process = true,
  }) async {
    await _api.postMultipart(
      '/courses/${_id(courseId)}/documents',
      fields: {'process': process.toString()},
      fileName: fileName,
      bytes: bytes,
    );
  }

//___________________________________________
  Future<void> deleteDocument(String courseId, String documentId) async {
    await _api.delete('/courses/${_id(courseId)}/documents/${_id(documentId)}');
  }

  Future<void> startProcessing(String courseId) async {
    await _api.post('/courses/${_id(courseId)}/process');
  }

  Future<void> reprocess(String courseId) async {
    await _api.post('/courses/${_id(courseId)}/reprocess');
  }
}
