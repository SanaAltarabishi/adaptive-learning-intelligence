import 'package:flutter/foundation.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../../core/config.dart';
import '../../../core/constants/app_strings.dart';
import '../../../core/errors/api_exception.dart';
import '../../../core/theme/app_colors.dart';
import '../../../core/theme/app_tokens.dart';
import '../../../core/widgets/loading_view.dart';
import '../application/session_controller.dart';

class AuthLoadingScreen extends StatelessWidget {
  const AuthLoadingScreen({super.key});

  @override
  Widget build(BuildContext context) => const Scaffold(body: LoadingView());
}

/// The backend could not verify the session. The hint says which layer is broken.
class AuthErrorScreen extends ConsumerWidget {
  const AuthErrorScreen({super.key});

  static String _hint(Object? error) {
    if (error is! ApiException) return error?.toString() ?? '';
    return switch (error.kind) {
      ApiErrorKind.unauthorized => AppStrings.authHint401,
      ApiErrorKind.notFound => AppStrings.authHint404,
      ApiErrorKind.server => AppStrings.authHintServer,
      ApiErrorKind.network ||
      ApiErrorKind.timeout =>
        AppStrings.authHintNetwork(AppConfig.apiBaseUrl),
      _ => error.message,
    };
  }

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final error = ref.watch(sessionControllerProvider).error;
    final controller = ref.read(sessionControllerProvider.notifier);

    return Scaffold(
      body: Center(
        child: Padding(
          padding: const EdgeInsets.all(AppSpacing.xl),
          child: ConstrainedBox(
            constraints: const BoxConstraints(maxWidth: 420),
            child: Column(
              mainAxisSize: MainAxisSize.min,
              children: [
                const Icon(Icons.cloud_off_rounded,
                    size: 48, color: AppColors.inkFaint),
                const SizedBox(height: AppSpacing.lg),
                const Text(
                  AppStrings.authErrorTitle,
                  textAlign: TextAlign.center,
                  style: TextStyle(fontSize: 20, fontWeight: FontWeight.w700),
                ),
                const SizedBox(height: AppSpacing.sm),
                Text(
                  _hint(error),
                  textAlign: TextAlign.center,
                  style: const TextStyle(color: AppColors.inkSoft),
                ),
                if (kDebugMode && error is ApiException) ...[
                  const SizedBox(height: AppSpacing.sm),
                  SelectableText(
                    'HTTP ${error.statusCode ?? '-'} · ${error.kind.name}'
                    '${error.detail == null ? '' : '\n${error.detail}'}',
                    textAlign: TextAlign.center,
                    style: const TextStyle(fontSize: 12, color: AppColors.inkFaint),
                  ),
                ],
                const SizedBox(height: AppSpacing.xl),
                FilledButton(
                  onPressed: controller.retry,
                  child: const Text(AppStrings.retry),
                ),
                const SizedBox(height: AppSpacing.sm),
                TextButton(
                  onPressed: () async {
                    try {
                      await controller.signOut();
                    } on Object {
                      if (context.mounted) {
                        ScaffoldMessenger.of(context).showSnackBar(
                          const SnackBar(content: Text(AppStrings.errSignOut)),
                        );
                      }
                    }
                  },
                  child: const Text(AppStrings.signOut),
                ),
              ],
            ),
          ),
        ),
      ),
    );
  }
}


