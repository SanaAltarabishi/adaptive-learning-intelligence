import 'auth_user.dart';

abstract interface class AuthRepository {
  Future<AuthUser> currentUser();
  Future<void> signIn({required String email, required String password});
  Future<bool> signUp({required String email, required String password});
  Future<void> signOut();
}
