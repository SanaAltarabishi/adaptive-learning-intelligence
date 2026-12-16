import 'dart:async';
import 'dart:convert';

import 'package:http/http.dart' as http;

import '../constants/app_strings.dart';
import '../errors/api_exception.dart';
import '../logging/app_logger.dart';

typedef _Send = Future<http.Response> Function(Map<String, String> headers);

/// Thin JSON client for the backend:
///  - adds the Supabase bearer token
///  - single-flight 401 refresh so parallel requests never race token rotation
///  - retries 502/503/504 once for idempotent GETs
///  - surfaces safe backend validation/conflict messages for 400/403/409/422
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
  Future<bool>? _inFlightRefresh;

  Future<dynamic> get(String path, {Duration timeout = _defaultTimeout}) =>
      _execute(
        'GET',
        path,
        (headers) => _client.get(_uri(path), headers: headers),
        timeout: timeout,
        retryGateway: true,
      );

  Future<dynamic> delete(String path, {Duration timeout = _defaultTimeout}) =>
      _execute(
        'DELETE',
        path,
        (headers) => _client.delete(_uri(path), headers: headers),
        timeout: timeout,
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


  // ------------------------------------------------------------------ streaming
  /// POST a JSON body and receive newline-delimited JSON events (one object per line).
  ///
  /// Auth and the single-flight 401 refresh behave exactly like normal requests. Non-2xx
  /// answers throw the same safe [ApiException]s. Network chunks are re-assembled into whole
  /// lines (UTF-8 and line boundaries may fall anywhere inside a chunk). Cancelling the
  /// subscription closes the connection, which makes the server cancel generation.
  Stream<Map<String, dynamic>> postJsonLines(
    String path,
    Map<String, dynamic> body, {
    Duration connectTimeout = const Duration(seconds: 60),
    Duration idleTimeout = const Duration(seconds: 120),
  }) async* {
    final response = await _openStream(
      'POST',
      path,
      accept: 'application/x-ndjson',
      body: body,
      connectTimeout: connectTimeout,
    );
    await for (final line in _lines(response, idleTimeout)) {
      if (line.trim().isEmpty) continue;
      try {
        final decoded = jsonDecode(line);
        if (decoded is Map<String, dynamic>) yield decoded;
      } on FormatException {
        AppLog.w(_tag, 'POST $path: skipped a malformed stream line');
      }
    }
  }

  /// GET a server-sent-events stream and yield the name of every event. Keep-alive comments
  /// are swallowed. The server closes the stream periodically; the caller reconnects.
  Stream<String> getEvents(
    String path, {
    Duration connectTimeout = const Duration(seconds: 30),
    Duration idleTimeout = const Duration(seconds: 70),
  }) async* {
    final response = await _openStream(
      'GET',
      path,
      accept: 'text/event-stream',
      connectTimeout: connectTimeout,
    );
    var name = 'message';
    await for (final line in _lines(response, idleTimeout)) {
      if (line.isEmpty) {
        yield name;
        name = 'message';
      } else if (line.startsWith('event:')) {
        name = line.substring(6).trim();
      }
    }
  }

  Stream<String> _lines(http.StreamedResponse response, Duration idleTimeout) {
    return response.stream
        .transform(utf8.decoder)
        .transform(const LineSplitter())
        .timeout(
      idleTimeout,
      onTimeout: (sink) {
        sink.addError(const ApiException(
          AppStrings.errTimeout,
          kind: ApiErrorKind.timeout,
        ));
        sink.close();
      },
    ).transform(
      StreamTransformer<String, String>.fromHandlers(
        handleError: (error, stackTrace, sink) => sink.addError(
          error is ApiException
              ? error
              : ApiException(
                  AppStrings.errNetwork,
                  kind: ApiErrorKind.network,
                  detail: error.toString(),
                ),
          stackTrace,
        ),
      ),
    );
  }

  Future<http.StreamedResponse> _openStream(
    String method,
    String path, {
    required String accept,
    required Duration connectTimeout,
    Map<String, dynamic>? body,
  }) async {
    Future<http.StreamedResponse> attempt() async {
      final request = http.Request(method, _uri(path))
        ..headers['Accept'] = accept;
      final token = _accessToken();
      if (token != null && token.isNotEmpty) {
        request.headers['Authorization'] = 'Bearer $token';
      }
      if (body != null) {
        request.headers['Content-Type'] = 'application/json';
        request.body = jsonEncode(body);
      }
      try {
        return await _client.send(request).timeout(connectTimeout);
      } on TimeoutException {
        throw const ApiException(AppStrings.errTimeout, kind: ApiErrorKind.timeout);
      } on Object catch (error) {
        throw ApiException(
          AppStrings.errNetwork,
          kind: ApiErrorKind.network,
          detail: error.toString(),
        );
      }
    }

    var response = await attempt();
    if (response.statusCode == 401) {
      await response.stream.drain<void>();
      final refreshed = await _refreshOnce();
      if (refreshed) response = await attempt();
      if (!refreshed || response.statusCode == 401) {
        await _onSessionExpired();
      }
    }
    if (response.statusCode < 200 || response.statusCode >= 300) {
      _decode(method, path, await http.Response.fromStream(response)); // throws
    }
    return response;
  }

  Uri _uri(String path) => Uri.parse('$_baseUrl$path');

  Future<bool> _refreshOnce() {
    final pending = _inFlightRefresh;
    if (pending != null) return pending;
    final future = _refreshSession().whenComplete(() {
      _inFlightRefresh = null;
    });
    _inFlightRefresh = future;
    return future;
  }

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
      final refreshed = await _refreshOnce();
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
    final serverMessage =
        data is Map<String, dynamic> ? data['message'] as String? : null;
    throw ApiException(
      _messageFor(status, serverMessage),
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

  static String _messageFor(int status, String? serverMessage) {
    final safe = serverMessage?.trim();
    if (safe != null &&
        safe.isNotEmpty &&
        safe.length <= 220 &&
        const {400, 403, 409, 422}.contains(status)) {
      return safe;
    }
    return switch (status) {
      401 => AppStrings.errSession,
      403 => AppStrings.errForbidden,
      404 => AppStrings.errNotFound,
      400 || 409 || 422 => AppStrings.errValidation,
      >= 500 => AppStrings.errServer,
      _ => AppStrings.errUnknown,
    };
  }
}

