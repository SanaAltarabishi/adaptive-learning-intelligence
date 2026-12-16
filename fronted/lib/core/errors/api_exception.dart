import '../constants/app_strings.dart';

enum ApiErrorKind {
  network,
  timeout,
  unauthorized,
  forbidden,
  notFound,
  validation,
  server,
  invalidResponse,
  unknown,
}

class ApiException implements Exception {
  const ApiException(
    this.message, {
    this.kind = ApiErrorKind.unknown,
    this.statusCode,
    this.detail,
  });

  /// Safe to show to the user.
  final String message;
  final ApiErrorKind kind;
  final int? statusCode;

  /// Raw technical detail (response body, socket message). Debug screens only.
  final String? detail;

  @override
  String toString() => 'ApiException($kind, status=$statusCode): $message';
}

/// User-facing text for any error.
String errorMessage(Object error) =>
    error is ApiException ? error.message : AppStrings.errUnknown;


