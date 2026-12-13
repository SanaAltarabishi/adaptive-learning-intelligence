abstract final class Routes {
  static const splash = '/';
  static const loading = '/loading';
  static const login = '/login';
  static const authError = '/auth-error';
  static const student = '/student';
  static const admin = '/admin';

  static String courseMap(String courseId) =>
      '/courses/${Uri.encodeComponent(courseId)}';

  static String stage(String courseId, String conceptId) =>
      '${courseMap(courseId)}/stages/${Uri.encodeComponent(conceptId)}';

  static String quiz(String courseId, String conceptId) =>
      '${stage(courseId, conceptId)}/quiz';
}
