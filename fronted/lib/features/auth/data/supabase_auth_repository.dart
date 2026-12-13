import 'package:supabase_flutter/supabase_flutter.dart' hide AuthUser;

import '../../../core/logging/app_logger.dart';
import '../../../core/networking/api_client.dart';
import '../domain/auth_repository.dart';
import '../domain/auth_user.dart';

class SupabaseAuthRepository implements AuthRepository {
  const SupabaseAuthRepository(this._supabase, this._api);

  final SupabaseClient _supabase;
  final ApiClient _api;

  @override
  Future<AuthUser> currentUser() async {
    final data = await _api.get('/auth/me') as Map<String, dynamic>;
    final user = AuthUser(id: data['id'] as String, role: data['role'] as String);
    AppLog.i('Auth', 'GET /auth/me -> role=${user.role}');
    return user;
  }

  @override
  Future<void> signIn({required String email, required String password}) async {
    await _supabase.auth.signInWithPassword(email: email, password: password);
  }

  @override
  Future<bool> signUp({required String email, required String password}) async {
    final response = await _supabase.auth.signUp(email: email, password: password);
    return response.session != null;
  }

  @override
  Future<void> signOut() => _supabase.auth.signOut(scope: SignOutScope.local);
}
