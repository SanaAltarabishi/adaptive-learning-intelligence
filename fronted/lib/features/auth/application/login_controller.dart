import 'package:flutter/foundation.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:supabase_flutter/supabase_flutter.dart' hide AuthUser;

import '../../../core/constants/app_strings.dart';
import '../../../core/logging/app_logger.dart';
import '../../../core/providers.dart';

@immutable
class LoginState {
  const LoginState({
    this.email = '',
    this.password = '',
    this.obscure = true,
    this.busy = false,
    this.emailError,
    this.passwordError,
    this.error,
    this.info,
  });

  final String email;
  final String password;
  final bool obscure;
  final bool busy;
  final String? emailError;
  final String? passwordError;
  final String? error;
  final String? info;

  /// [clearMessages] wipes every message first; messages passed in the same call are kept.
  LoginState copyWith({
    String? email,
    String? password,
    bool? obscure,
    bool? busy,
    String? emailError,
    String? passwordError,
    String? error,
    String? info,
    bool clearMessages = false,
  }) =>
      LoginState(
        email: email ?? this.email,
        password: password ?? this.password,
        obscure: obscure ?? this.obscure,
        busy: busy ?? this.busy,
        emailError: clearMessages ? emailError : (emailError ?? this.emailError),
        passwordError:
            clearMessages ? passwordError : (passwordError ?? this.passwordError),
        error: clearMessages ? error : (error ?? this.error),
        info: clearMessages ? info : (info ?? this.info),
      );
}

final loginControllerProvider =
    NotifierProvider<LoginController, LoginState>(LoginController.new);

class LoginController extends Notifier<LoginState> {
  static const _tag = 'Login';

  @override
  LoginState build() => const LoginState();

  void setEmail(String value) =>
      state = state.copyWith(email: value, clearMessages: true);

  void setPassword(String value) =>
      state = state.copyWith(password: value, clearMessages: true);

  void toggleObscure() => state = state.copyWith(obscure: !state.obscure);

  Future<void> submit({required bool signUp}) async {
    final current = state;
    if (current.busy) return;

    final email = current.email.trim();
    final emailError =
        email.isEmpty || !email.contains('@') ? AppStrings.emailInvalid : null;
    final passwordError =
        current.password.isEmpty ? AppStrings.passwordRequired : null;
    if (emailError != null || passwordError != null) {
      state = current.copyWith(
        clearMessages: true,
        emailError: emailError,
        passwordError: passwordError,
      );
      return;
    }

    state = current.copyWith(busy: true, clearMessages: true);
    final repository = ref.read(authRepositoryProvider);
    try {
      if (signUp) {
        final hasSession =
            await repository.signUp(email: email, password: current.password);
        state = state.copyWith(
          busy: false,
          clearMessages: true,
          info: hasSession
              ? AppStrings.accountCreatedSignedIn
              : AppStrings.accountCreatedVerify,
        );
      } else {
        await repository.signIn(email: email, password: current.password);
        state = const LoginState();
      }
    } on AuthException catch (error) {
      AppLog.w(_tag,
          'auth failed: status=${error.statusCode} code=${error.code} message=${error.message}');
      state = state.copyWith(
        busy: false,
        clearMessages: true,
        error: _messageFor(error, signUp),
      );
    } on Object catch (error, stackTrace) {
      AppLog.e(_tag, 'unexpected failure', error: error, stackTrace: stackTrace);
      state = state.copyWith(
        busy: false,
        clearMessages: true,
        error: AppStrings.errUnknown,
      );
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
