import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:http/http.dart' as http;
import 'package:supabase_flutter/supabase_flutter.dart';

import '../features/admin/data/admin_repository.dart';
import '../features/admin/data/document_picker.dart';
import '../features/auth/data/supabase_auth_repository.dart';
import '../features/auth/domain/auth_repository.dart';
import '../features/learning/data/api_learning_repository.dart';
import '../features/learning/domain/learning_repository.dart';
import 'config.dart';
import 'constants/app_strings.dart';
import 'errors/api_exception.dart';
import 'logging/app_logger.dart';
import 'networking/api_client.dart';

/// Composition root: the only place that wires concrete classes together.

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

final authRepositoryProvider = Provider<AuthRepository>(
  (ref) => SupabaseAuthRepository(
    ref.watch(supabaseClientProvider),
    ref.watch(apiClientProvider),
  ),
);

final learningRepositoryProvider = Provider<LearningRepository>(
  (ref) => ApiLearningRepository(ref.watch(apiClientProvider)),
);

final adminRepositoryProvider = Provider<AdminRepository>(
  (ref) => AdminRepository(ref.watch(apiClientProvider)),
);

final documentPickerProvider =
    Provider<DocumentPicker>((ref) => const DocumentPicker());
