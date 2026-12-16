import 'package:flutter/foundation.dart';

/// Build-time configuration. Values come from a per-environment JSON file:
///   flutter run --dart-define-from-file=config/dev.json
/// Only PUBLIC values belong here (Supabase URL + anon/publishable key, API URL).
/// There is deliberately NO default for API_BASE_URL: a silent default such as
/// 10.0.2.2 only works from the Android emulator and turns a missing setting into a
/// 30-second network timeout that is hard to diagnose.
class AppConfig {
  const AppConfig._();

  static const supabaseUrl = String.fromEnvironment('SUPABASE_URL');
  static const supabaseAnonKey = String.fromEnvironment('SUPABASE_ANON_KEY');
  static const apiBaseUrl = String.fromEnvironment('API_BASE_URL');

  /// Everything that is wrong with the configuration, in plain words.
  static List<String> get problems {
    final out = <String>[];

    if (supabaseUrl.isEmpty) out.add('SUPABASE_URL is missing');
    if (supabaseAnonKey.isEmpty) out.add('SUPABASE_ANON_KEY is missing');
    if (apiBaseUrl.isEmpty) {
      out.add('API_BASE_URL is missing');
    }
    if (supabaseUrl.toUpperCase().contains('PROJECT_REF') ||
        supabaseAnonKey.toUpperCase().contains('PUBLIC_ANON')) {
      out.add(
          'SUPABASE_URL / SUPABASE_ANON_KEY still contain the placeholder values');
    } else {
      final uri = Uri.tryParse(apiBaseUrl);
      if (uri == null || !uri.hasScheme || uri.host.isEmpty) {
        out.add('API_BASE_URL is not a valid URL: $apiBaseUrl');
      } else if (kReleaseMode && uri.scheme != 'https') {
        out.add('API_BASE_URL must use https in release builds: $apiBaseUrl');
      }
    }
    return out;
  }

  static bool get isConfigured => problems.isEmpty;
}


