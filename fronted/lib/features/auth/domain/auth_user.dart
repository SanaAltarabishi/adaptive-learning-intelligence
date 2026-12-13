class AuthUser {
  const AuthUser({required this.id, required this.role});

  final String id;
  final String role;

  bool get isAdmin => role == 'admin';
}
