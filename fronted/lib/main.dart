import 'package:flutter/foundation.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:supabase_flutter/supabase_flutter.dart';
import 'app.dart';
import 'core/config.dart';
import 'core/logging/app_logger.dart';
import 'core/logging/provider_logger.dart';
import 'core/widgets/config_error_app.dart';

Future<void> main() async {
  WidgetsFlutterBinding.ensureInitialized();
  _installErrorHooks();

  if (!AppConfig.isConfigured) {
    AppLog.e('Boot', 'Invalid configuration: ${AppConfig.problems.join('; ')}');
    runApp(ConfigErrorApp(problems: AppConfig.problems));
    return;
  }

  AppLog.i('Boot', 'API_BASE_URL = ${AppConfig.apiBaseUrl}');
  AppLog.i('Boot', 'SUPABASE_URL = ${AppConfig.supabaseUrl}');

  await Supabase.initialize(
    url: AppConfig.supabaseUrl,
    publishableKey: AppConfig.supabaseAnonKey,
  );

  runApp(
    ProviderScope(
      observers: [if (kDebugMode) AppProviderObserver()],
      child: const AdaptiveLearningApp(),
    ),
  );
}

/// Everything that escapes a widget or an async gap ends up in the console with a tag.
void _installErrorHooks() {
  FlutterError.onError = (details) {
    AppLog.e('Flutter', details.exceptionAsString(), stackTrace: details.stack);
    FlutterError.presentError(details);
  };
  PlatformDispatcher.instance.onError = (error, stack) {
    AppLog.e('Unhandled', error.toString(), stackTrace: stack);
    return true;
  };
}


