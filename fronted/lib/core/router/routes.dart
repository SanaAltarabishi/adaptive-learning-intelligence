abstract final class Routes {
  static const splash = '/';
  static const loading = '/loading';
  static const login = '/login';
  static const authError = '/auth-error';
  static const home = '/home';

  static String courseMap(String courseId) =>
      '/courses/${Uri.encodeComponent(courseId)}';

  static String placement(String courseId) => '${courseMap(courseId)}/placement';

  static String studyPlan(String courseId) => '${courseMap(courseId)}/plan';

  static String progress(String courseId) => '${courseMap(courseId)}/progress';

  static String stage(String courseId, String conceptId) =>
      '${courseMap(courseId)}/stages/${Uri.encodeComponent(conceptId)}';

  static String quiz(String courseId, String conceptId) =>
      '${stage(courseId, conceptId)}/quiz';
}
