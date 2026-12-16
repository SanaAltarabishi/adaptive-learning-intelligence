import 'package:flutter/foundation.dart';

enum LogLevel { debug, info, warning, error }

/// Tiny tagged logger. Output looks like:
///   12:01:44.512 I/HTTP: GET /courses -> 200 (84 ms)
/// Debug builds print everything; release builds only warnings and errors.
abstract final class AppLog {
  static LogLevel minLevel = kDebugMode ? LogLevel.debug : LogLevel.warning;

  static void d(String tag, String message) =>
      _write(LogLevel.debug, tag, message);

  static void i(String tag, String message) =>
      _write(LogLevel.info, tag, message);

  static void w(String tag, String message, {Object? error}) =>
      _write(LogLevel.warning, tag, message, error: error);

  static void e(
    String tag,
    String message, {
    Object? error,
    StackTrace? stackTrace,
  }) =>
      _write(LogLevel.error, tag, message, error: error, stackTrace: stackTrace);

  static void _write(
    LogLevel level,
    String tag,
    String message, {
    Object? error,
    StackTrace? stackTrace,
  }) {
    if (level.index < minLevel.index) return;
    final time = DateTime.now().toIso8601String().substring(11, 23);
    final letter = switch (level) {
      LogLevel.debug => 'D',
      LogLevel.info => 'I',
      LogLevel.warning => 'W',
      LogLevel.error => 'E',
    };
    debugPrint('$time $letter/$tag: $message');
    if (error != null) debugPrint('    cause: $error');
    if (stackTrace != null) {
      final lines = stackTrace.toString().split('\n').take(8).join('\n');
      debugPrint(lines);
    }
  }
}


