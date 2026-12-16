import 'dart:async';

import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:supabase_flutter/supabase_flutter.dart' hide AuthUser;

import '../../../core/logging/app_logger.dart';
import '../../../core/providers.dart';
import '../domain/auth_user.dart';

/// Who is signed in right now, as the backend sees them (`GET /auth/me`).
/// null  = signed out, loading = checking, error = the backend could not verify us.
final sessionControllerProvider =
    AsyncNotifierProvider<SessionController, AuthUser?>(SessionController.new);

class SessionController extends AsyncNotifier<AuthUser?> {
  static const _tag = 'Session';

  var _epoch = 0;
  var _ready = false;

  @override
  Future<AuthUser?> build() async {
    _ready = false;
    final auth = ref.watch(supabaseClientProvider).auth;
    final subscription = auth.onAuthStateChange.listen(_onAuthEvent);
    ref.onDispose(subscription.cancel);

    try {
      if (auth.currentSession == null) return null;
      AppLog.d(_tag, 'Found a saved session, verifying with the API');
      return await ref.read(authRepositoryProvider).currentUser();
    } finally {
      _ready = true;
    }
  }

  Future<void> signOut() => ref.read(authRepositoryProvider).signOut();

  Future<void> retry() => _load();

  void _onAuthEvent(AuthState data) {
    final event = data.event;
    AppLog.d(_tag, 'auth event: ${event.name} (ready=$_ready)');
    if (!_ready) return;

    if (event == AuthChangeEvent.signedOut) {
      _epoch++;
      state = const AsyncData(null);
    } else if (event == AuthChangeEvent.signedIn) {
      final known = state.valueOrNull;
      if (known != null && known.id == data.session?.user.id) return;
      unawaited(_load());
    }
  }

  Future<void> _load() async {
    final epoch = ++_epoch;
    state = const AsyncLoading();
    final result = await AsyncValue.guard<AuthUser?>(
      () => ref.read(authRepositoryProvider).currentUser(),
    );
    if (epoch == _epoch) state = result;
  }
}


