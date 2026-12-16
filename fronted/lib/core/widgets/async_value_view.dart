import 'package:flutter/foundation.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../errors/api_exception.dart';
import 'error_view.dart';
import 'loading_view.dart';

/// One consistent loading / error / data presentation for every AsyncValue.
/// While refreshing it keeps showing the previous data instead of flashing a spinner.
class AsyncValueView<T> extends StatelessWidget {
  const AsyncValueView({
    super.key,
    required this.value,
    required this.data,
    this.onRetry,
    this.loadingMessage,
  });

  final AsyncValue<T> value;
  final Widget Function(T data) data;
  final VoidCallback? onRetry;
  final String? loadingMessage;

  @override
  Widget build(BuildContext context) => value.when(
        skipLoadingOnReload: true,
        skipLoadingOnRefresh: true,
        data: data,
        loading: () => LoadingView(message: loadingMessage),
        error: (error, _) => ErrorView(
          message: errorMessage(error),
          details: kDebugMode ? _details(error) : null,
          onRetry: onRetry,
        ),
      );

  static String _details(Object error) {
    if (error is ApiException) {
      final status = error.statusCode == null ? '' : 'HTTP ${error.statusCode} · ';
      return '$status${error.kind.name}${error.detail == null ? '' : '\n${error.detail}'}';
    }
    return error.toString();
  }
}


