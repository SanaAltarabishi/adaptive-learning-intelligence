// fronted/lib/features/auth/application/login_controller.dart
import 'package:flutter/foundation.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:supabase_flutter/supabase_flutter.dart' hide AuthUser;

import '../../../core/constants/app_strings.dart';
import '../../../core/logging/app_logger.dart';
import '../../../core/providers.dart';

@immutable
class LoginState {
  const LoginState({this.busy = false, this.error, this.info});

  final bool busy;
  final String? error;
  final String? info;
}

final loginControllerProvider =
    NotifierProvider.autoDispose<LoginController, LoginState>(LoginController.new);

class LoginController extends AutoDisposeNotifier<LoginState> {
  static const _tag = 'Login';

  @override
  LoginState build() => const LoginState();

  Future<void> submit({
    required String email,
    required String password,
    required bool signUp,
  }) async {
    if (state.busy) return;
    state = const LoginState(busy: true);
    final repository = ref.read(authRepositoryProvider);
    try {
      if (signUp) {
        final hasSession =
            await repository.signUp(email: email.trim(), password: password);
        state = LoginState(
          info: hasSession
              ? AppStrings.accountCreatedSignedIn
              : AppStrings.accountCreatedVerify,
        );
      } else {
        await repository.signIn(email: email.trim(), password: password);
        state = const LoginState();
      }
    } on AuthException catch (error) {
      AppLog.w(_tag, 'auth failed: code=${error.code}');
      state = LoginState(error: _messageFor(error, signUp));
    } on Object catch (error, stackTrace) {
      AppLog.e(_tag, 'unexpected failure', error: error, stackTrace: stackTrace);
      state = const LoginState(error: AppStrings.errUnknown);
    }
  }

  static String _messageFor(AuthException error, bool signUp) =>
      switch (error.code) {
        'email_not_confirmed' => AppStrings.verifyEmailFirst,
        'over_request_rate_limit' ||
        'over_email_send_rate_limit' =>
          AppStrings.tooManyAttempts,
        _ => signUp ? AppStrings.signUpFailed : AppStrings.signInFailed,
      };
}
