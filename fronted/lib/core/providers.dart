import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:http/http.dart' as http;
import 'package:supabase_flutter/supabase_flutter.dart';

import '../features/auth/data/supabase_auth_repository.dart';
import '../features/courses/data/courses_repository.dart';
import '../features/courses/data/document_picker.dart';
import '../features/learning/data/api_learning_repository.dart';
import '../features/learning/data/study_plan_repository.dart';
import 'config.dart';
import 'constants/app_strings.dart';
import 'errors/api_exception.dart';
import 'logging/app_logger.dart';
import 'networking/api_client.dart';

final supabaseClientProvider =
    Provider<SupabaseClient>((ref) => Supabase.instance.client);

final httpClientProvider = Provider<http.Client>((ref) {
  final client = http.Client();
  ref.onDispose(client.close);
  return client;
});

final apiClientProvider = Provider<ApiClient>((ref) {
  final supabase = ref.watch(supabaseClientProvider);
  return ApiClient(
    client: ref.watch(httpClientProvider),
    baseUrl: AppConfig.apiBaseUrl,
    accessToken: () => supabase.auth.currentSession?.accessToken,
    refreshSession: () async {
      try {
        return (await supabase.auth.refreshSession()).session != null;
      } on AuthRetryableFetchException {
        throw const ApiException(
          AppStrings.errNetwork,
          kind: ApiErrorKind.network,
        );
      } on AuthException {
        return false;
      }
    },
    onSessionExpired: () async {
      AppLog.w('Auth', 'Session expired - signing out locally');
      await supabase.auth.signOut(scope: SignOutScope.local);
    },
  );
});

final authRepositoryProvider = Provider<SupabaseAuthRepository>(
  (ref) => SupabaseAuthRepository(
    ref.watch(supabaseClientProvider),
    ref.watch(apiClientProvider),
  ),
);

final learningRepositoryProvider = Provider<ApiLearningRepository>(
  (ref) => ApiLearningRepository(ref.watch(apiClientProvider)),
);

final studyPlanRepositoryProvider = Provider<StudyPlanRepository>(
  (ref) => StudyPlanRepository(ref.watch(apiClientProvider)),
);

final coursesRepositoryProvider = Provider<CoursesRepository>(
  (ref) => CoursesRepository(ref.watch(apiClientProvider)),
);

final documentPickerProvider =
    Provider<DocumentPicker>((ref) => const DocumentPicker());
