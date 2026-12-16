import 'package:flutter_riverpod/flutter_riverpod.dart';

import 'app_logger.dart';

/// Logs every provider that fails, with its name, so a red screen can be traced
/// back to the controller that produced it.
class AppProviderObserver extends ProviderObserver {
  @override
  void providerDidFail(
    ProviderBase<Object?> provider,
    Object error,
    StackTrace stackTrace,
    ProviderContainer container,
  ) {
    final name = provider.name ?? provider.runtimeType.toString();
    AppLog.e('Provider', '$name failed: $error', stackTrace: stackTrace);
  }
}


