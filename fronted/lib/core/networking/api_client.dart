import 'dart:async';
import 'dart:convert';

import 'package:http/http.dart' as http;

import '../constants/app_strings.dart';
import '../errors/api_exception.dart';
import '../logging/app_logger.dart';

typedef _Send = Future<http.Response> Function(Map<String, String> headers);

/// Thin JSON client for the backend.
///  - adds the Supabase bearer token
///  - on 401: refreshes the session once and replays the request, else signs out
///  - on 502/503/504 (GET only): retries once
///  - maps every failure to an [ApiException] with a user-safe message
///  - logs one line per request: `GET /courses -> 200 (84 ms)`
class ApiClient {
  ApiClient({
    required http.Client client,
    required String baseUrl,
    required String? Function() accessToken,
    required Future<bool> Function() refreshSession,
    required Future<void> Function() onSessionExpired,
  })  : _client = client,
        _baseUrl = baseUrl.endsWith('/')
            ? baseUrl.substring(0, baseUrl.length - 1)
            : baseUrl,
        _accessToken = accessToken,
        _refreshSession = refreshSession,
        _onSessionExpired = onSessionExpired;

  static const _tag = 'HTTP';
  static const _defaultTimeout = Duration(seconds: 30);

  final http.Client _client;
  final String _baseUrl;
  final String? Function() _accessToken;
  final Future<bool> Function() _refreshSession;
  final Future<void> Function() _onSessionExpired;

  Future<dynamic> get(String path, {Duration timeout = _defaultTimeout}) =>
      _execute(
        'GET',
        path,
        (headers) => _client.get(_uri(path), headers: headers),
        timeout: timeout,
        retryGateway: true,
      );

  Future<dynamic> post(
    String path, [
    Map<String, dynamic>? body,
    Duration timeout = _defaultTimeout,
  ]) =>
      _execute(
        'POST',
        path,
        (headers) => _client.post(
          _uri(path),
          headers: {...headers, 'Content-Type': 'application/json'},
          body: jsonEncode(body ?? const <String, dynamic>{}),
        ),
        timeout: timeout,
      );

  Future<dynamic> postMultipart(
    String path, {
    required Map<String, String> fields,
    required String fileName,
    required List<int> bytes,
    Duration timeout = const Duration(minutes: 5),
  }) =>
      _execute(
        'POST',
        path,
        (headers) async {
          final request = http.MultipartRequest('POST', _uri(path))
            ..headers.addAll(headers)
            ..fields.addAll(fields)
            ..files.add(
              http.MultipartFile.fromBytes('file', bytes, filename: fileName),
            );
          return http.Response.fromStream(await _client.send(request));
        },
        timeout: timeout,
      );

  Uri _uri(String path) => Uri.parse('$_baseUrl$path');

  Future<dynamic> _execute(
    String method,
    String path,
    _Send send, {
    required Duration timeout,
    bool retryGateway = false,
  }) async {
    var response = await _attempt(method, path, send, timeout);

    if (response.statusCode == 401) {
      AppLog.w(_tag, '$method $path -> 401, trying to refresh the session');
      final refreshed = await _refreshSession();
      if (refreshed) response = await _attempt(method, path, send, timeout);
      if (!refreshed || response.statusCode == 401) {
        await _onSessionExpired();
      }
    }

    if (retryGateway && const {502, 503, 504}.contains(response.statusCode)) {
      final wait = (int.tryParse(response.headers['retry-after'] ?? '') ?? 1)
          .clamp(1, 5)
          .toInt();
      AppLog.w(_tag, '$method $path -> ${response.statusCode}, retrying in ${wait}s');
      await Future<void>.delayed(Duration(seconds: wait));
      response = await _attempt(method, path, send, timeout);
    }

    return _decode(method, path, response);
  }

  Future<http.Response> _attempt(
    String method,
    String path,
    _Send send,
    Duration timeout,
  ) async {
    final headers = <String, String>{'Accept': 'application/json'};
    final token = _accessToken();
    if (token != null && token.isNotEmpty) {
      headers['Authorization'] = 'Bearer $token';
    }
    final watch = Stopwatch()..start();
    try {
      final response = await send(headers).timeout(timeout);
      AppLog.d(_tag,
          '$method $path -> ${response.statusCode} (${watch.elapsedMilliseconds} ms)');
      return response;
    } on TimeoutException {
      AppLog.w(_tag,
          '$method $path timed out after ${watch.elapsedMilliseconds} ms (limit ${timeout.inSeconds}s)');
      throw const ApiException(
        AppStrings.errTimeout,
        kind: ApiErrorKind.timeout,
      );
    } on Object catch (error) {
      AppLog.w(_tag, '$method $path failed before a response', error: error);
      throw ApiException(
        AppStrings.errNetwork,
        kind: ApiErrorKind.network,
        detail: error.toString(),
      );
    }
  }

  dynamic _decode(String method, String path, http.Response response) {
    final status = response.statusCode;
    final success = status >= 200 && status < 300;

    dynamic data;
    if (response.bodyBytes.isNotEmpty) {
      try {
        data = jsonDecode(utf8.decode(response.bodyBytes));
      } on FormatException {
        if (success) {
          throw const ApiException(
            AppStrings.errInvalidResponse,
            kind: ApiErrorKind.invalidResponse,
          );
        }
      }
    }
    if (success) return data;

    final body = utf8.decode(response.bodyBytes, allowMalformed: true);
    final detail = body.length > 400 ? '${body.substring(0, 400)}…' : body;
    AppLog.w(_tag, '$method $path failed: $status $detail');
    throw ApiException(
      _messageFor(status),
      kind: _kindFor(status),
      statusCode: status,
      detail: detail,
    );
  }

  static ApiErrorKind _kindFor(int status) => switch (status) {
        401 => ApiErrorKind.unauthorized,
        403 => ApiErrorKind.forbidden,
        404 => ApiErrorKind.notFound,
        400 || 409 || 422 => ApiErrorKind.validation,
        >= 500 => ApiErrorKind.server,
        _ => ApiErrorKind.unknown,
      };

  static String _messageFor(int status) => switch (status) {
        401 => AppStrings.errSession,
        403 => AppStrings.errForbidden,
        404 => AppStrings.errNotFound,
        400 || 409 || 422 => AppStrings.errValidation,
        >= 500 => AppStrings.errServer,
        _ => AppStrings.errUnknown,
      };
}
