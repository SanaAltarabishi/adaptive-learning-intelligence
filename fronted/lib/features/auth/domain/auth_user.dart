/// The signed-in user. There are no roles: everybody manages their own courses.
class AuthUser {
  const AuthUser({required this.id, this.email});

  final String id;
  final String? email;
}
