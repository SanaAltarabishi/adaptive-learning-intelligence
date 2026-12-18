import 'package:supabase_flutter/supabase_flutter.dart' hide AuthUser;

import '../../../core/logging/app_logger.dart';
import '../../../core/networking/api_client.dart';
import '../domain/auth_user.dart';

class SupabaseAuthRepository {
  const SupabaseAuthRepository(this._supabase, this._api);

  final SupabaseClient _supabase;
  final ApiClient _api;

  Future<AuthUser> currentUser() async {
    final data = await _api.get('/auth/me') as Map<String, dynamic>;
    final user =
        AuthUser(id: data['id'] as String, email: data['email'] as String?);
    AppLog.i('Auth', 'GET /auth/me -> signed in');
    return user;
  }

  Future<void> signIn({required String email, required String password}) async {
    await _supabase.auth.signInWithPassword(email: email, password: password);
  }

  Future<bool> signUp({required String email, required String password}) async {
    final response =
        await _supabase.auth.signUp(email: email, password: password);
    return response.session != null;
  }

  Future<void> signOut() => _supabase.auth.signOut(scope: SignOutScope.local);
}
